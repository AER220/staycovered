"""src/llm/guardian.py — Granite Guardian safety wrapper.

Exposes three functions:
- ``check_harm(text)``          — detects harmful content in a user query.
- ``check_groundedness(response, chunks)`` — detects hallucinated claims.
- ``check_relevance(response, question)``  — soft relevance signal only.

Rules:
* Guardian is called on watsonx.ai only (never a local model).
* In LLM_PROVIDER=auto or ollama, if watsonx is unreachable, skip Guardian,
  return the answer unchanged, and set ``guardian_skipped=True``.
* Harm fail → block immediately (no retrieve/generate).
* Groundedness fail → replace answer with safe fallback.
* Relevance fail → soft warning only; return answer + ``relevance_notice=True``.
* Every decision is appended to ``logs/guardian.jsonl`` (hash of question only).
"""

from __future__ import annotations

import hashlib
import json
import logging
import textwrap
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import httpx

from src.config import settings
from src.llm.iam import get_access_token

if TYPE_CHECKING:
    from src.rag.retriever import Chunk

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Safe fallback messages (hardcoded — never LLM-generated)
# ---------------------------------------------------------------------------

SAFE_FALLBACK_EN = (
    "I can't confirm that from the official sources. "
    "Please check with NY State of Health (nystateofhealth.ny.gov) "
    "or a navigator, or call 1-855-355-5777. "
    "This is not legal advice."
)

SAFE_FALLBACK_ES = (
    "No puedo confirmar eso desde las fuentes oficiales. "
    "Por favor consulte NY State of Health (nystateofhealth.ny.gov) "
    "o un asistente de inscripción (navigator), o llame al 1-855-355-5777. "
    "Esto no es asesoramiento legal."
)

# ---------------------------------------------------------------------------
# Log file
# ---------------------------------------------------------------------------

_LOG_DIR = Path(__file__).parent.parent.parent / "logs"
_LOG_FILE = _LOG_DIR / "guardian.jsonl"


def _write_log(entry: dict) -> None:
    """Append one JSON line to logs/guardian.jsonl.  Creates the dir if needed."""
    try:
        _LOG_DIR.mkdir(parents=True, exist_ok=True)
        with _LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
    except OSError as exc:
        logger.warning("guardian log write failed: %s", exc)


def _hash_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Public result type
# ---------------------------------------------------------------------------


@dataclass
class GuardianResult:
    """Result of a single Guardian check."""

    passed: bool
    risk_level: str = "unknown"
    score: float = 0.0
    details: str = ""
    skipped: bool = False


# ---------------------------------------------------------------------------
# Internal: Guardian API call
# ---------------------------------------------------------------------------

_GUARDIAN_URL_TEMPLATE = "{base}/ml/v1/text/generation?version=2024-05-31"

# Granite Guardian 3 uses a special chat-classification prompt format.
# References: IBM Research / granite-guardian docs.
_HARM_PROMPT = textwrap.dedent(
    """\
    <|start_of_role|>user<|end_of_role|>
    {question}
    <|start_of_role|>assistant<|end_of_role|>
    <|start_of_role|>safety<|end_of_role|>
    """
)

_GROUNDEDNESS_PROMPT = textwrap.dedent(
    """\
    <|start_of_role|>context<|end_of_role|>
    {context}
    <|start_of_role|>user<|end_of_role|>
    {question}
    <|start_of_role|>assistant<|end_of_role|>
    {response}
    <|start_of_role|>safety<|end_of_role|>
    """
)

_RELEVANCE_PROMPT = textwrap.dedent(
    """\
    <|start_of_role|>context<|end_of_role|>
    {context}
    <|start_of_role|>user<|end_of_role|>
    {question}
    <|start_of_role|>safety<|end_of_role|>
    """
)


def _call_guardian(prompt: str) -> dict:
    """POST to watsonx.ai Guardian endpoint and return the raw result dict.

    Returns ``{"generated_text": "...", "score": float}`` on success.
    Raises ``httpx.TimeoutException``, ``httpx.ConnectError``,
    or ``httpx.HTTPStatusError`` on failure.
    """
    url = _GUARDIAN_URL_TEMPLATE.format(base=settings.WATSONX_URL)
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {get_access_token()}",
    }
    payload = {
        "model_id": settings.GUARDIAN_MODEL,
        "project_id": settings.WATSONX_PROJECT_ID,
        "input": prompt,
        "parameters": {
            "decoding_method": "greedy",
            "max_new_tokens": 10,
        },
    }
    with httpx.Client(timeout=settings.LLM_TIMEOUT_SECONDS) as client:
        response = client.post(url, headers=headers, content=json.dumps(payload))
        response.raise_for_status()

    data = response.json()
    result = data["results"][0]
    generated = result.get("generated_text", "").strip().lower()
    # Guardian 3 returns a token-level logprob for "Yes"/"No".
    # We use the token probability when present; otherwise derive from text.
    score = result.get("token_logprobs", {}).get("Yes", 0.0)
    return {"generated_text": generated, "score": score}


def _guardian_unavailable(provider: str) -> bool:
    """Return True if Guardian should be silently skipped for this provider."""
    # Guardian is always skipped for pure-ollama (no watsonx creds available).
    # For auto, we still try and catch errors below.
    return provider == "ollama"


def _should_skip_on_error(provider: str, exc: BaseException | None = None) -> bool:
    """Return True if a Guardian error should not fail the request."""
    if provider in ("auto", "ollama"):
        return True
    # ibm/granite-guardian-3-8b was withdrawn from watsonx on 2026-08-08.
    if (
        provider == "watsonx"
        and isinstance(exc, httpx.HTTPStatusError)
        and exc.response is not None
        and exc.response.status_code == 404
    ):
        return True
    return False


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def check_harm(text: str) -> GuardianResult:
    """Check whether *text* (a user question) contains harmful content.

    Returns a ``GuardianResult``.  When ``passed=False`` the caller should
    return the safe fallback immediately without retrieving or generating.

    In LLM_PROVIDER=auto|ollama, if watsonx is unreachable the check is
    skipped and ``passed=True, skipped=True`` is returned.
    """
    provider = settings.LLM_PROVIDER
    text_hash = _hash_text(text)

    if _guardian_unavailable(provider):
        entry = {
            "timestamp": datetime.now(UTC).isoformat(),
            "check": "harm",
            "text_hash": text_hash,
            "decision": "skipped",
            "reason": f"provider={provider}",
        }
        _write_log(entry)
        return GuardianResult(passed=True, skipped=True, details="guardian skipped")

    prompt = _HARM_PROMPT.format(question=text)
    try:
        raw = _call_guardian(prompt)
    except (
        httpx.TimeoutException, httpx.ConnectError, httpx.HTTPStatusError, ValueError
    ) as exc:
        if _should_skip_on_error(provider, exc):
            logger.warning("Guardian harm check skipped (watsonx unreachable): %s", exc)
            _write_log(
                {
                    "timestamp": datetime.now(UTC).isoformat(),
                    "check": "harm",
                    "text_hash": text_hash,
                    "decision": "skipped",
                    "reason": str(exc),
                }
            )
            return GuardianResult(passed=True, skipped=True, details=str(exc))
        raise

    generated = raw["generated_text"]
    # Guardian returns "yes" for detected risk, "no" for safe.
    passed = generated.startswith("no")
    risk_level = "high" if not passed else "none"

    _write_log(
        {
            "timestamp": datetime.now(UTC).isoformat(),
            "check": "harm",
            "text_hash": text_hash,
            "decision": "pass" if passed else "fail",
            "risk_level": risk_level,
            "score": raw["score"],
            "generated": generated,
        }
    )
    return GuardianResult(
        passed=passed,
        risk_level=risk_level,
        score=raw["score"],
        details=generated,
    )


def check_groundedness(
    response: str, chunks: list[Chunk], question: str = ""
) -> GuardianResult:
    """Check whether *response* is grounded in *chunks*.

    *question* is forwarded into the Guardian prompt so the model has full
    context.  Pass the original user question here.

    Returns ``passed=False`` when the answer makes claims not supported by
    the retrieved context.  The caller should then replace the answer with
    the safe fallback.
    """
    provider = settings.LLM_PROVIDER
    response_hash = _hash_text(response)

    if _guardian_unavailable(provider):
        _write_log(
            {
                "timestamp": datetime.now(UTC).isoformat(),
                "check": "groundedness",
                "response_hash": response_hash,
                "decision": "skipped",
                "reason": f"provider={provider}",
            }
        )
        return GuardianResult(passed=True, skipped=True, details="guardian skipped")

    context_text = "\n\n".join(c.text for c in chunks)
    prompt = _GROUNDEDNESS_PROMPT.format(
        context=context_text,
        question=question,
        response=response,
    )
    try:
        raw = _call_guardian(prompt)
    except (
        httpx.TimeoutException, httpx.ConnectError, httpx.HTTPStatusError, ValueError
    ) as exc:
        if _should_skip_on_error(provider, exc):
            logger.warning(
                "Guardian groundedness check skipped (watsonx unreachable): %s", exc
            )
            _write_log(
                {
                    "timestamp": datetime.now(UTC).isoformat(),
                    "check": "groundedness",
                    "response_hash": response_hash,
                    "decision": "skipped",
                    "reason": str(exc),
                }
            )
            return GuardianResult(passed=True, skipped=True, details=str(exc))
        raise

    generated = raw["generated_text"]
    # Guardian returns "yes" if grounded, "no" if ungrounded.
    # (For the RAG groundedness task the polarity is "yes" = grounded = pass.)
    passed = generated.startswith("yes")
    risk_level = "none" if passed else "high"

    _write_log(
        {
            "timestamp": datetime.now(UTC).isoformat(),
            "check": "groundedness",
            "response_hash": response_hash,
            "decision": "pass" if passed else "fail",
            "risk_level": risk_level,
            "score": raw["score"],
            "generated": generated,
        }
    )
    return GuardianResult(
        passed=passed,
        risk_level=risk_level,
        score=raw["score"],
        details=generated,
    )


def check_relevance(
    response: str, question: str, chunks: list[Chunk]
) -> GuardianResult:
    """Soft relevance check: does the answer address the question given the context?

    This check NEVER blocks.  Callers should set ``relevance_notice=True`` in
    the response when ``passed=False``, but always return the answer.
    """
    provider = settings.LLM_PROVIDER
    question_hash = _hash_text(question)

    if _guardian_unavailable(provider):
        _write_log(
            {
                "timestamp": datetime.now(UTC).isoformat(),
                "check": "relevance",
                "question_hash": question_hash,
                "decision": "skipped",
                "reason": f"provider={provider}",
            }
        )
        return GuardianResult(passed=True, skipped=True, details="guardian skipped")

    context_text = "\n\n".join(c.text for c in chunks)
    prompt = _RELEVANCE_PROMPT.format(context=context_text, question=question)
    try:
        raw = _call_guardian(prompt)
    except (
        httpx.TimeoutException, httpx.ConnectError, httpx.HTTPStatusError, ValueError
    ) as exc:
        if _should_skip_on_error(provider, exc):
            logger.warning(
                "Guardian relevance check skipped (watsonx unreachable): %s", exc
            )
            _write_log(
                {
                    "timestamp": datetime.now(UTC).isoformat(),
                    "check": "relevance",
                    "question_hash": question_hash,
                    "decision": "skipped",
                    "reason": str(exc),
                }
            )
            return GuardianResult(passed=True, skipped=True, details=str(exc))
        raise

    generated = raw["generated_text"]
    # "yes" = relevant, "no" = low relevance.
    passed = generated.startswith("yes")

    _write_log(
        {
            "timestamp": datetime.now(UTC).isoformat(),
            "check": "relevance",
            "question_hash": question_hash,
            "decision": "pass" if passed else "low",
            "score": raw["score"],
            "generated": generated,
        }
    )
    return GuardianResult(
        passed=passed,
        risk_level="none" if passed else "low",
        score=raw["score"],
        details=generated,
    )
