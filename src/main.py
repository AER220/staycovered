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
    """RAG pipeline (without Guardian — added Day 4).

    1. Retrieve top-K chunks from Chroma.
    2. Call the LLM (watsonx or Ollama fallback).
    3. Return the answer, citations, and backup_mode flag.
    """
    chunks = retrieve(body.question, settings.TOP_K)

    result = generate(body.question, chunks)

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
            "answer": result.text,
            "citations": citations,
            "backup_mode": result.backup_mode,
            "guardian_passed": True,  # placeholder until Day 4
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
