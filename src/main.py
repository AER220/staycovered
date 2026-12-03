"""StayCovered — FastAPI application entry point."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse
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
async def root() -> JSONResponse:
    """Serve the single-page shell."""
    return JSONResponse({"status": "ok", "provider": settings.LLM_PROVIDER})


# ---------------------------------------------------------------------- #
# Request / response models                                               #
# ---------------------------------------------------------------------- #


class ChatRequest(BaseModel):
    question: str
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
    ground = check_groundedness(result.text, chunks)
    guardian_skipped = guardian_skipped or ground.skipped

    guardian_passed = ground.passed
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


@app.post("/api/check-exempt")
async def check_exempt() -> JSONResponse:
    """YAML rules engine + AI explanation.  Implemented on Day 5."""
    return JSONResponse(
        {"detail": "Not implemented yet — coming Day 5."},
        status_code=501,
    )


@app.get("/api/sources")
async def sources() -> JSONResponse:
    """List of ingested source documents.  Implemented on Day 2."""
    return JSONResponse(
        {"detail": "Not implemented yet — coming Day 2."},
        status_code=501,
    )
