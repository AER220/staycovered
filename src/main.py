"""StayCovered — FastAPI application entry point."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from src.config import settings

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
    # Day 3: replace with FileResponse(static/index.html)
    return JSONResponse({"status": "ok", "provider": settings.LLM_PROVIDER})


# ---------------------------------------------------------------------- #
# API routes — stubs (501 Not Implemented until Day 3–5)                  #
# ---------------------------------------------------------------------- #


@app.post("/api/chat")
async def chat() -> JSONResponse:
    """RAG + Guardian pipeline.  Implemented on Day 3."""
    return JSONResponse(
        {"detail": "Not implemented yet — coming Day 3."},
        status_code=501,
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
