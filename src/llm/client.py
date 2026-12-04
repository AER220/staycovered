"""src/llm/client.py — Unified LLM interface for StayCovered.

Exposes a single ``generate(prompt, context_chunks)`` function that returns a
``GenerateResult(text, backup_mode)``.

Provider routing (driven by ``settings.LLM_PROVIDER``):

* ``watsonx`` — always call watsonx.ai; raise on error.
* ``ollama``  — always call local Ollama; no watsonx.ai calls.
* ``auto``    — try watsonx.ai first with a ``LLM_TIMEOUT_SECONDS`` timeout;
                on connection error, timeout, or HTTP 5xx retry with Ollama
                granite4:micro and set ``backup_mode=True``.

The RAG prompt instructs the model to:
- Answer only from the supplied context chunks.
- Include inline citations by source_id, e.g. [SOURCE:cms-ifc-2454].
- Respond in the same language as the question.
"""

from __future__ import annotations

import json
import logging
import textwrap
from dataclasses import dataclass, field

import httpx

from src.config import settings
from src.llm.iam import get_access_token
from src.rag.retriever import Chunk

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Public data types
# ---------------------------------------------------------------------------


@dataclass
class GenerateResult:
    """The result of a single LLM generation call."""

    text: str
    backup_mode: bool = field(default=False)


# ---------------------------------------------------------------------------
# Prompt builder
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = textwrap.dedent(
    """\
    You are StayCovered, a bilingual (English/Spanish) assistant that helps
    New York Medicaid members understand the 2027 community-engagement work
    requirements and how to keep their coverage.

    Rules:
    1. Answer ONLY from the context chunks provided below — do not use outside
       knowledge.
    2. For each factual claim include an inline citation in the form
       [SOURCE:<source_id>], e.g. [SOURCE:cms-ifc-2454].
    3. Reply in the same language as the user's question.
    4. If the context does not contain enough information to answer, say so and
       direct the user to NY State of Health (nystateofhealth.ny.gov) or
       1-855-355-5777.
    5. Never invent rules, dates, dollar amounts, or eligibility decisions.
    """
)


def _build_prompt(question: str, chunks: list[Chunk]) -> str:
    """Assemble the full prompt string sent to the LLM."""
    context_parts: list[str] = []
    for i, chunk in enumerate(chunks, start=1):
        header = f"[{i}] source_id={chunk.source_id}"
        if chunk.section:
            header += f" | section={chunk.section}"
        if chunk.page:
            header += f" | page={chunk.page}"
        context_parts.append(f"{header}\n{chunk.text}")

    context_block = "\n\n---\n\n".join(context_parts)

    return (
        f"<|system|>\n{_SYSTEM_PROMPT}\n\n"
        f"<|context|>\n{context_block}\n\n"
        f"<|user|>\n{question}\n\n"
        f"<|assistant|>"
    )


# ---------------------------------------------------------------------------
# watsonx.ai call
# ---------------------------------------------------------------------------



_STOP_MARKERS = ("<|user|>", "<|system|>", "<|context|>", "<|assistant|>")


def _clean_generated(text: str) -> str:
    """Cut model output at chat markers so they never reach the user."""
    t = (text or "").strip()
    cut = len(t)
    for marker in _STOP_MARKERS:
        i = t.find(marker)
        if i != -1:
            cut = min(cut, i)
    return t[:cut].strip()


def _call_watsonx(prompt: str) -> str:
    """POST a generation request to watsonx.ai and return the generated text.

    Raises ``httpx.TimeoutException`` or ``httpx.HTTPStatusError`` on failure
    so the caller can trigger the Ollama fallback.
    """
    url = f"{settings.WATSONX_URL}/ml/v1/text/generation?version=2024-05-31"

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {get_access_token()}",
    }
    payload = {
        "model_id": settings.GRANITE_MODEL,
        "project_id": settings.WATSONX_PROJECT_ID,
        "input": prompt,
        "parameters": {
            "decoding_method": "greedy",
            "max_new_tokens": 512,
            "stop_sequences": ["<|user|>", "<|system|>"],
        },
    }

    with httpx.Client(timeout=settings.LLM_TIMEOUT_SECONDS) as client:
        response = client.post(url, headers=headers, content=json.dumps(payload))
        response.raise_for_status()

    data = response.json()
    # watsonx.ai returns {"results": [{"generated_text": "..."}]}
    return _clean_generated(data["results"][0]["generated_text"])


# ---------------------------------------------------------------------------
# Ollama call
# ---------------------------------------------------------------------------


def _call_ollama(prompt: str, model: str) -> str:
    """POST a generation request to the local Ollama API and return the text.

    Uses the ``/api/generate`` endpoint with ``stream=false``.
    Raises ``httpx.HTTPStatusError`` on failure.
    """
    url = f"{settings.OLLAMA_URL}/api/generate"

    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
    }

    # Ollama on CPU may be slow; allow extra time.
    timeout = max(settings.LLM_TIMEOUT_SECONDS * 4, 60)
    with httpx.Client(timeout=timeout) as client:
        response = client.post(url, content=json.dumps(payload))
        response.raise_for_status()

    data = response.json()
    return data.get("response", "").strip()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def generate(prompt: str, context_chunks: list[Chunk]) -> GenerateResult:
    """Generate an LLM response grounded in *context_chunks*.

    *prompt* is the raw user question (not yet augmented).  The function
    builds the full RAG prompt internally.

    Returns a ``GenerateResult``.  When the Ollama fallback fires,
    ``backup_mode=True`` is set on the result.
    """
    full_prompt = _build_prompt(prompt, context_chunks)
    provider = settings.LLM_PROVIDER

    if provider == "ollama":
        text = _call_ollama(full_prompt, settings.GRANITE_FALLBACK_MODEL)
        return GenerateResult(text=text, backup_mode=False)

    if provider == "watsonx":
        text = _call_watsonx(full_prompt)
        return GenerateResult(text=text, backup_mode=False)

    # provider == "auto": try watsonx first, fall back to Ollama on error.
    try:
        text = _call_watsonx(full_prompt)
        return GenerateResult(text=text, backup_mode=False)
    except (
        httpx.TimeoutException,
        httpx.ConnectError,
        httpx.HTTPStatusError,
        ValueError,
    ) as exc:
        logger.warning(
            "watsonx.ai call failed (%s: %s) — retrying with Ollama %s",
            type(exc).__name__,
            exc,
            settings.GRANITE_FALLBACK_MODEL,
        )
        text = _call_ollama(full_prompt, settings.GRANITE_FALLBACK_MODEL)
        return GenerateResult(text=text, backup_mode=True)
