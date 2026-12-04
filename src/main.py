"""StayCovered — FastAPI application entry point."""

from __future__ import annotations

import logging
import textwrap
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from src.config import settings
from src.llm.client import generate
from src.llm.guardian import (
    SAFE_FALLBACK_EN,
    SAFE_FALLBACK_ES,
    check_groundedness,
    check_harm,
    check_relevance,
)
from src.rag.retriever import retrieve
from src.rules.engine import AnswerValue, evaluate

logger = logging.getLogger(__name__)

app = FastAPI(
    title="StayCovered",
    description=(
        "Bilingual NY Medicaid work-rules assistant. "
        "IBM AI Builders Challenge North America — AI for Good track."
    ),
    version="0.1.0",
)

# Serve the plain HTML/CSS/JS frontend from static/
_STATIC_DIR = Path(__file__).parent.parent / "static"
app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")


# ---------------------------------------------------------------------- #
# Health / root                                                           #
# ---------------------------------------------------------------------- #


@app.get("/", include_in_schema=False)
async def root() -> FileResponse:
    """Serve the single-page shell."""
    return FileResponse(_STATIC_DIR / "index.html", media_type="text/html")


@app.get("/health")
async def health() -> JSONResponse:
    """Return service health and active LLM provider."""
    return JSONResponse({"status": "ok", "provider": settings.LLM_PROVIDER})


# ---------------------------------------------------------------------- #
# Request / response models                                               #
# ---------------------------------------------------------------------- #


class ChatRequest(BaseModel):
    question: str
    lang: str = "en"


class CheckExemptRequest(BaseModel):
    answers: dict[str, AnswerValue]
    lang: str = "en"


# ---------------------------------------------------------------------- #
# API routes                                                              #
# ---------------------------------------------------------------------- #


@app.post("/api/chat")
async def chat(body: ChatRequest) -> JSONResponse:
    """RAG pipeline with Granite Guardian checks.

    1. Guardian harm check on the question — block immediately if it fails.
    2. Retrieve top-K chunks from Chroma.
    3. Call the LLM (watsonx or Ollama fallback).
    4. Guardian groundedness check — replace answer with fallback if it fails.
    5. Guardian relevance check (soft) — set relevance_notice if low.
    6. Return the answer, citations, and all guardian flags.
    """
    # ------------------------------------------------------------------ #
    # 1. Harm check                                                        #
    # ------------------------------------------------------------------ #
    harm = check_harm(body.question)
    if not harm.passed:
        fallback = SAFE_FALLBACK_EN if body.lang != "es" else SAFE_FALLBACK_ES
        return JSONResponse(
            {
                "answer": fallback,
                "citations": [],
                "backup_mode": False,
                "guardian_passed": False,
                "guardian_blocked_reason": "harm",
                "guardian_skipped": False,
                "relevance_notice": False,
            },
        )

    # ------------------------------------------------------------------ #
    # 2. Retrieve                                                          #
    # ------------------------------------------------------------------ #
    chunks = retrieve(body.question, settings.TOP_K)

    # ------------------------------------------------------------------ #
    # 3. Generate                                                          #
    # ------------------------------------------------------------------ #
    result = generate(body.question, chunks)

    # ------------------------------------------------------------------ #
    # 4. Groundedness check                                                #
    # ------------------------------------------------------------------ #
    guardian_skipped = harm.skipped
    ground = check_groundedness(result.text, chunks, question=body.question)
    guardian_skipped = guardian_skipped or ground.skipped

    # guardian_passed is False when any check failed OR when any check was skipped
    guardian_passed = ground.passed and not guardian_skipped
    guardian_blocked_reason: str | None = None

    if not ground.passed:
        answer = SAFE_FALLBACK_EN if body.lang != "es" else SAFE_FALLBACK_ES
        guardian_blocked_reason = "groundedness"
    else:
        answer = result.text

    # ------------------------------------------------------------------ #
    # 5. Relevance check (soft)                                            #
    # ------------------------------------------------------------------ #
    rel = check_relevance(result.text, body.question, chunks)
    guardian_skipped = guardian_skipped or rel.skipped
    # Re-evaluate guardian_passed now that we know rel.skipped
    if rel.skipped:
        guardian_passed = False
    relevance_notice = not rel.passed

    # ------------------------------------------------------------------ #
    # 6. Build citations and return                                        #
    # ------------------------------------------------------------------ #
    citations = [
        {
            "source_id": c.source_id,
            "title": c.title,
            "url": c.url,
            "page": c.page,
            "section": c.section,
        }
        for c in chunks
    ]

    return JSONResponse(
        {
            "answer": answer,
            "citations": citations,
            "backup_mode": result.backup_mode,
            "guardian_passed": guardian_passed,
            "guardian_skipped": guardian_skipped,
            "guardian_blocked_reason": guardian_blocked_reason,
            "relevance_notice": relevance_notice,
        }
    )


@app.get("/api/exempt-questions")
async def exempt_questions() -> JSONResponse:
    """Return all exemption questions in EN and ES from the YAML rules file.

    No LLM call.  Used by the front-end to build the questionnaire.
    """
    from src.rules.engine import _load_rules  # noqa: PLC0415

    categories, _, _ = _load_rules()
    questions = [
        {
            "id": cat["id"],
            "question_en": cat["question_en"].strip(),
            "question_es": cat["question_es"].strip(),
        }
        for cat in categories
    ]
    return JSONResponse({"questions": questions})


# ---------------------------------------------------------------------- #
# Prompt used for the AI explanation in /api/check-exempt                  #
# ---------------------------------------------------------------------- #

_EXEMPT_SYSTEM_PROMPT = textwrap.dedent(
    """\
    You are StayCovered, a bilingual assistant helping New York Medicaid
    members understand whether they qualify for a work-rule exemption.

    You have been given the OFFICIAL DETERMINATION from the rules engine:
    {determination}

    Your job is ONLY to explain that determination in plain language at a
    6th-grade reading level, in {language}.

    Rules:
    1. Do NOT change, contradict, or reinterpret the determination.
    2. Use only the matched-category explanations and what-to-bring
       information provided in the context below.
    3. Always end with:
       - What documents the person should bring (from the context).
       - The official source citations provided.
       - "This is not legal advice. Confirm with your county or an
          asistente de inscripción (navigator)."
       - "Call NY State of Health: 1-855-355-5777."
    4. If the determination is NOT EXEMPT, say clearly that the person
       will need to meet the 80-hour-per-month requirement (or $580/month
       in earnings, based on the current federal minimum wage × 80 hours).
       Do not soften or contradict this.
    5. For any "not sure" questions, tell the user to ask a navigator
       about those specific topics.

    CONTEXT:
    {context}
    """
)


@app.post("/api/check-exempt")
async def check_exempt(body: CheckExemptRequest) -> JSONResponse:
    """Rules engine + AI plain-language explanation.

    1. Run the deterministic engine — result is authoritative.
    2. Build a context string from matched YAML entries.
    3. Call Granite to explain the result in plain language (6th-grade).
    4. Run Guardian groundedness check on the AI explanation.
    5. If groundedness fails, return the YAML explanation text directly.
    6. Always include matched categories, what to bring, source citations,
       legal disclaimer, and phone number.
    """
    result = evaluate(body.answers)
    lang = body.lang
    is_es = lang == "es"

    # ------------------------------------------------------------------ #
    # Build context from matched categories                               #
    # ------------------------------------------------------------------ #
    _EXEMPT_EN = "EXEMPT — the person qualifies for a work-rule exemption."
    _EXEMPT_ES = (
        "EXENTO/A — la persona califica para una exención del requisito de trabajo."
    )
    _NOT_EXEMPT_EN = (
        "NOT EXEMPT — the person does not qualify for a work-rule exemption."
    )
    _NOT_EXEMPT_ES = (
        "NO EXENTO/A — la persona no califica para una exención"
        " del requisito de trabajo."
    )

    if result.matched_categories:
        determination = _EXEMPT_ES if is_es else _EXEMPT_EN
        context_parts: list[str] = []
        for cat in result.matched_categories:
            explanation = cat.explanation_es if is_es else cat.explanation_en
            what_to_bring = cat.what_to_bring_es if is_es else cat.what_to_bring_en
            context_parts.append(
                f"Category: {cat.id}\n"
                f"Explanation: {explanation}\n"
                f"What to bring: {what_to_bring}\n"
                f"Source: {cat.source_id}, {cat.source_section},"
                f" p.{cat.source_page}"
            )
        context_text = "\n\n---\n\n".join(context_parts)
    else:
        determination = _NOT_EXEMPT_ES if is_es else _NOT_EXEMPT_EN
        # Include the educational-program note in the context so the AI
        # explains it correctly (it is NOT an exemption).
        edu_note = result.not_exempt_note_es if is_es else result.not_exempt_note_en
        if is_es:
            context_text = (
                "No se encontraron categorías de exención. La persona debe"
                " cumplir el requisito de participación comunitaria de 80"
                " horas por mes (o ganar al menos el salario mínimo federal"
                " × 80 horas por mes)."
            )
        else:
            context_text = (
                "No matching exemption categories found. The person must"
                " meet the 80-hour-per-month community engagement requirement"
                " (or earn at least the federal minimum wage × 80 hours"
                " per month)."
            )
        if edu_note:
            context_text = context_text + "\n\n" + edu_note

    not_sure_note = ""
    if result.not_sure_ids:
        ids_str = ", ".join(result.not_sure_ids)
        if is_es:
            not_sure_note = (
                f"\n\nEl usuario respondió 'no estoy seguro/a' para: {ids_str}."
                " Dígale que consulte a un asistente de inscripción (navigator)"
                " sobre estos temas."
            )
        else:
            not_sure_note = (
                f"\n\nThe user answered 'not sure' for: {ids_str}. "
                "Tell them to ask a navigator about these topics specifically."
            )

    full_context = context_text + not_sure_note
    language_name = "Spanish" if is_es else "English"

    # ------------------------------------------------------------------ #
    # Build the prompt and call Granite                                   #
    # ------------------------------------------------------------------ #
    prompt = _EXEMPT_SYSTEM_PROMPT.format(
        determination=determination,
        language=language_name,
        context=full_context,
    )

    llm_result = generate(prompt, [])

    # ------------------------------------------------------------------ #
    # Guardian groundedness check on the AI explanation                  #
    # ------------------------------------------------------------------ #
    # Build fake chunks from the YAML text so Guardian can verify
    from src.rag.retriever import Chunk  # noqa: PLC0415

    yaml_chunks = [
        Chunk(
            text=full_context,
            source_id="exemption_rules_yaml",
            title="Exemption Rules (YAML)",
            url="",
            page="",
            section="",
        )
    ]
    ground = check_groundedness(
        llm_result.text,
        yaml_chunks,
        question=determination,
    )

    if (not ground.passed) or ground.skipped:
        # Guardian failed or was skipped (model withdrawn) — use YAML text directly
        if result.matched_categories:
            if is_es:
                ai_explanation = "\n\n".join(
                    cat.explanation_es for cat in result.matched_categories
                )
            else:
                ai_explanation = "\n\n".join(
                    cat.explanation_en for cat in result.matched_categories
                )
        else:
            if is_es:
                ai_explanation = (
                    "Según sus respuestas, no parece que califique para una"
                    " exención. Deberá cumplir el requisito de 80 horas por mes"
                    " (o el equivalente en ingresos mensuales). Un asistente de"
                    " inscripción (navigator) oficial puede revisar su situación."
                )
            else:
                ai_explanation = (
                    "Based on your answers, you do not appear to qualify for"
                    " an exemption. You will need to meet the 80-hour-per-month"
                    " requirement (or the equivalent in monthly earnings)."
                    " An official asistente de inscripción (navigator) can"
                    " review your situation."
                )
        guardian_fallback = True
    else:
        ai_explanation = llm_result.text
        guardian_fallback = False

    # ------------------------------------------------------------------ #
    # Assemble response                                                   #
    # ------------------------------------------------------------------ #
    citations = [
        {
            "source_id": cat.source_id,
            "section": cat.source_section,
            "page": cat.source_page,
        }
        for cat in result.matched_categories
    ]

    disclaimer = (
        "This is not legal advice. Confirm with your county or an "
        "asistente de inscripción (navigator)."
        if not is_es
        else "Esto no es asesoramiento legal. Confirme con su condado o "
        "con un asistente de inscripción (navigator)."
    )

    not_exempt_note = result.not_exempt_note_es if is_es else result.not_exempt_note_en

    return JSONResponse(
        {
            "exempt": result.exempt,
            "matched_category_ids": [c.id for c in result.matched_categories],
            "not_sure_ids": result.not_sure_ids,
            "explanation": ai_explanation,
            "not_exempt_note": not_exempt_note,
            "what_to_bring": list(dict.fromkeys(
                (cat.what_to_bring_es if is_es else cat.what_to_bring_en).strip()
                for cat in result.matched_categories
                if (cat.what_to_bring_es if is_es else cat.what_to_bring_en).strip()
            )),
            "citations": citations,
            "disclaimer": disclaimer,
            "phone": "1-855-355-5777",
            "guardian_fallback_used": guardian_fallback,
            "backup_mode": llm_result.backup_mode,
        }
    )


@app.get("/api/sources")
async def sources() -> JSONResponse:
    """List of ingested source documents.  Implemented on Day 2."""
    return JSONResponse(
        {"detail": "Not implemented yet — coming Day 2."},
        status_code=501,
    )
