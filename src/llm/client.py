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
import re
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
    6. Do not say all applicants, everyone, or all Medicaid members must meet
       the work requirement. Use the context's own words for who is affected.
       If the context says only some adults are affected, or lists people who
       do not have to complete the requirement, include that. If a source says
       an applicable individual must complete hours, also say any other way the
       context says someone may meet the requirement, such as monthly income.
       Do not decide whether the requirement applies to the person asking.
    7. Do not call school an exemption unless the context lists school as one.
       If the context says going to school at least half time is a way to meet
       the requirement, describe it that way. Do not call school SNAP student
       eligibility. Quote a SNAP exception only as the context states it.
    8. If New York and federal sources in the context differ, say both and
       cite each one. Do not present only the federal rule as New York's rule.
    9. Do not say a monthly income below the amount the context gives for
       meeting the requirement by income alone is enough by itself. If the
       context has a worked example of income that equals some hours and still
       needs more hours, report that example exactly as written.
    10. Do not say that going to school less than half time meets the hourly
       requirement by itself. If the context says some of those education
       hours may still count, say that, and use only the credit-hour math that
       is in the context.
    11. Never repeat chat markers or context headers in the answer, such as
       <|user|> or a line that starts with [1] source_id=. Do not tell the
       person they are exempt or that they have met the requirement. Describe
       what the sources say. They can use the Exemption Checker in this app
       and NY State of Health.
    12. If no New York source is in the context, do not call the rules
       New York rules. Name the source you actually used.
    13. Do not say "most adults" must meet the work requirement unless the
       context uses that wording for the work requirement. Do not use
       Medicaid renewal wording to describe the work requirement.
    14. Do not say the person has met the requirement or is considered to
       have met it. If the context says someone may meet it, use that
       wording.
    15. Cite a source only for a claim that appears in that source's
       context chunks. Do not attach a CMS citation to a New York page
       example, or the reverse.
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



_STOP_MARKERS = ("<|",)
_HYPHEN_CHARS = "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"
_SOURCE_ID_RE = re.compile(
    r"SOURCE\s*:\s*([A-Za-z0-9][A-Za-z0-9._\-\u2010-\u2015\u2212]*)",
    re.IGNORECASE,
)
_DOLLAR_RE = re.compile(r"\$\s*\d{1,3}(?:,\d{3})*(?:\.\d+)?")
_HOURS_RE = re.compile(
    r"\b(\d{1,3}(?:,\d{3})*(?:\.\d+)?)\s*(?:hours?|hrs?|horas?)\b",
    re.IGNORECASE,
)
_AGE_RE = re.compile(
    r"\b(?:ages?\s+)?(\d{1,2})\s*[-\u2010-\u2015\u2212]\s*(\d{1,2})\b",
    re.IGNORECASE,
)
_MONTH = (
    r"(?:january|february|march|april|may|june|july|august|september|"
    r"october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|"
    r"oct|nov|dec)\.?"
)
_DATE_RE = re.compile(
    rf"\b{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?(?:\s*,)?\s+\d{{4}}\b"
    rf"|\b{_MONTH}\s+\d{{4}}\b"
    rf"|\b\d{{1,2}}/\d{{1,2}}/\d{{2,4}}\b",
    re.IGNORECASE,
)


def _norm_hyphens(s: str) -> str:
    for ch in _HYPHEN_CHARS:
        s = s.replace(ch, "-")
    return s



def _clean_generated(text: str) -> str:
    """Cut model output at chat markers so they never reach the user."""
    t = (text or "").strip()
    cut = len(t)
    for marker in _STOP_MARKERS:
        i = t.find(marker)
        if i != -1:
            cut = min(cut, i)
    return t[:cut].strip()


def _strip_unknown_sources(text: str, allowed: set[str]) -> str:
    """Remove SOURCE: tags whose id was not in the retrieved chunks."""
    allowed_l = {_norm_hyphens(a).lower() for a in allowed if a}

    def repl(m: re.Match[str]) -> str:
        sid = _norm_hyphens(m.group(1))
        if sid.lower() in allowed_l:
            return m.group(0).replace(m.group(1), sid)
        return ""

    t = _SOURCE_ID_RE.sub(repl, text or "")
    t = re.sub(r"\(\s*\)", "", t)
    t = re.sub(r"\[\s*\]", "", t)
    t = re.sub(r"【\s*】", "", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    t = re.sub(r" +([.,;:])", r"\1", t)
    return t.strip()


def _context_blob(chunks: list[Chunk]) -> str:
    parts: list[str] = []
    for chunk in chunks:
        parts.append(chunk.text or "")
        parts.append(chunk.title or "")
    blob = _norm_hyphens("\n".join(parts)).lower().replace(",", "")
    return re.sub(r"\s+", " ", blob)


def _number_in_blob(num: str, blob: str) -> bool:
    compact = num.replace(",", "").replace(" ", "")
    if not compact:
        return True
    return re.search(rf"(?<![\d.]){re.escape(compact)}(?![\d.])", blob) is not None


def _date_in_blob(raw: str, blob: str) -> bool:
    d = _norm_hyphens(raw).lower().replace(",", " ").replace(".", " ")
    d = re.sub(r"\s+", " ", d).strip()
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{2,4})$", d)
    if m:
        month, day, year = int(m.group(1)), int(m.group(2)), m.group(3)
        if len(year) == 2:
            year = "20" + year
        slash = f"{month}/{day}/{year}"
        return slash in blob.replace(" ", "")
    parts = d.split()
    if len(parts) < 2:
        return False
    month = parts[0][:3]
    year = parts[-1]
    if not re.fullmatch(r"\d{4}", year):
        return False
    day = ""
    if len(parts) >= 3:
        day = re.sub(r"(?:st|nd|rd|th)$", "", parts[1])
        if not day.isdigit():
            return False
    for mm in re.finditer(re.escape(year), blob):
        window = blob[max(0, mm.start() - 40) : mm.end() + 16]
        if not re.search(rf"\b{re.escape(month)}", window):
            continue
        if not day:
            return True
        if re.search(rf"\b{int(day)}\b", window):
            return True
    return False


def _sentence_grounded(sentence: str, blob: str) -> bool:
    s = _norm_hyphens(sentence)
    for m in _DOLLAR_RE.finditer(s):
        if not _number_in_blob(m.group(0).lstrip("$"), blob):
            return False
    for m in _HOURS_RE.finditer(s):
        if not _number_in_blob(m.group(1), blob):
            return False
    for m in _AGE_RE.finditer(s):
        a, b = int(m.group(1)), int(m.group(2))
        if 15 <= a <= 80 and 15 <= b <= 80 and a < b:
            if not re.search(rf"\b{a}\s*(?:-|to)\s*{b}\b", blob):
                return False
    for m in _DATE_RE.finditer(s):
        if not _date_in_blob(m.group(0), blob):
            return False
    return True


def _drop_ungrounded_facts(text: str, chunks: list[Chunk]) -> str:
    """Drop sentences whose dollar, hour, age, or date is not in the context."""
    t = text or ""
    if not t.strip():
        return t
    blob = _context_blob(chunks)
    kept: list[str] = []
    for block in t.split("\n"):
        if not block.strip():
            kept.append(block)
            continue
        lead = ""
        rest = block
        mlead = re.match(r"(\s*(?:\*|-|\d+\.)\s+)", block)
        if mlead:
            lead = mlead.group(1)
            rest = block[mlead.end() :]
        parts = re.split(r"(?<=[.!?])\s+", rest)
        kept_parts = [p for p in parts if p and _sentence_grounded(p, blob)]
        if kept_parts:
            kept.append(lead + " ".join(kept_parts))
    out = "\n".join(kept)
    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    if out:
        return out
    return (
        "The retrieved sources do not include the figures in that draft answer. "
        "See NY State of Health (nystateofhealth.ny.gov) or call 1-855-355-5777."
    )


def _tidy_answer(text: str, allowed: set[str], chunks: list[Chunk]) -> str:
    return _drop_ungrounded_facts(_strip_unknown_sources(text, allowed), chunks)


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
    allowed = {chunk.source_id for chunk in context_chunks if chunk.source_id}

    if provider == "ollama":
        text = _call_ollama(full_prompt, settings.GRANITE_FALLBACK_MODEL)
        return GenerateResult(text=_tidy_answer(text, allowed, context_chunks), backup_mode=False)

    if provider == "watsonx":
        text = _call_watsonx(full_prompt)
        return GenerateResult(text=_tidy_answer(text, allowed, context_chunks), backup_mode=False)

    # provider == "auto": try watsonx first, fall back to Ollama on error.
    try:
        text = _call_watsonx(full_prompt)
        return GenerateResult(text=_tidy_answer(text, allowed, context_chunks), backup_mode=False)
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
        return GenerateResult(text=_tidy_answer(text, allowed, context_chunks), backup_mode=True)
