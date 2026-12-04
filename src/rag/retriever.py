"""src/rag/retriever.py — Chroma-backed RAG retriever.

Loads the pre-built Chroma collection once at import time (read-only).
Exposes ``retrieve(query, top_k)`` which returns a list of Chunk objects.

Each Chunk carries: text, source_id, title, url, page, section.

When the query language is Spanish the retriever also ensures the Spanish
source (nysoh-fact-sheet-es) is included in the results when present in the
collection, supplementing (not replacing) the semantic results.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from chromadb import PersistentClient
from chromadb.utils.embedding_functions import SentenceTransformerEmbeddingFunction

from src.config import settings

logger = logging.getLogger(__name__)

# The collection name used by the ingest pipeline.
_COLLECTION_NAME = "staycovered"
# Source ID of the dedicated Spanish-language document.
_SPANISH_SOURCE_ID = "nysoh-fact-sheet-es"
_NY_SOURCE_ID = "nydoh-work-requirement"

# Simple heuristics to detect Spanish queries without an NLP dependency.
# Only function/grammar words — no content words shared with English.
_ES_FUNCTION_WORDS = frozenset(
    [
        "qué",
        "que",
        "cómo",
        "como",
        "cuándo",
        "cuando",
        "dónde",
        "donde",
        "quién",
        "quien",
        "cuál",
        "cual",
        "cuánto",
        "cuanto",
        "necesito",
        "tengo",
        "puedo",
        "debo",
        "para",
        "con",
        "sin",
        "una",
        "uno",
        "las",
        "los",
        "del",
        "por",
        "está",
        "estoy",
        "mi",
        "mis",
        "más",
        "también",
    ]
)

# Unicode characters that unambiguously signal Spanish.
_ES_UNICODE_CHARS = frozenset("¿¡ñÑáéíóúüÁÉÍÓÚÜ")


def _is_spanish(text: str) -> bool:
    """Return True if the text appears to be Spanish.

    Triggers on:
    * any character in ``_ES_UNICODE_CHARS`` (¿, ñ, accented vowels), OR
    * at least 2 tokens matching the function-word list.
    """
    if any(ch in _ES_UNICODE_CHARS for ch in text):
        return True
    tokens = text.lower().split()
    matches = sum(1 for t in tokens if t in _ES_FUNCTION_WORDS)
    return matches >= 2


@dataclass
class Chunk:
    """A single retrieved chunk with its metadata."""

    text: str
    source_id: str
    title: str
    url: str
    page: str  # "5" or "10,11" or "" for web pages
    section: str


@lru_cache(maxsize=1)
def _get_collection() -> Any:
    """Load the Chroma collection once and cache it for the process lifetime."""
    ef = SentenceTransformerEmbeddingFunction(
        model_name="ibm-granite/granite-embedding-278m-multilingual"
    )
    client = PersistentClient(path=settings.CHROMA_PATH)
    collection = client.get_collection(name=_COLLECTION_NAME, embedding_function=ef)
    logger.info(
        "Chroma collection '%s' loaded from '%s' (%d items)",
        _COLLECTION_NAME,
        settings.CHROMA_PATH,
        collection.count(),
    )
    return collection


def _metadata_to_chunk(text: str, meta: dict[str, Any]) -> Chunk:
    return Chunk(
        text=text,
        source_id=meta.get("source_id", ""),
        title=meta.get("title", ""),
        url=meta.get("url", ""),
        page=meta.get("page", ""),
        section=meta.get("section", ""),
    )


def _diverse_chunks(chunks: list[Chunk], top_k: int) -> list[Chunk]:
    """Keep search order, but do not fill the list with one source.

    Take the first hit from each source first, then fill from the rest,
    and return at most top_k chunks.
    """
    if top_k <= 0:
        return []
    first: list[Chunk] = []
    rest: list[Chunk] = []
    seen: set[str] = set()
    for chunk in chunks:
        sid = chunk.source_id or ""
        if sid not in seen:
            seen.add(sid)
            first.append(chunk)
        else:
            rest.append(chunk)
    return (first + rest)[:top_k]


def retrieve(query: str, top_k: int | None = None) -> list[Chunk]:
    """Query the Chroma collection and return up to *top_k* Chunk objects.

    When the query appears to be in Spanish, the retriever also fetches the
    top-1 chunk from the dedicated Spanish source (nysoh-fact-sheet-es) and
    inserts it at the front of the results (deduplicated by source_id position).
    """
    if top_k is None:
        top_k = settings.TOP_K

    collection = _get_collection()
    fetch_k = min(20, max(top_k, top_k * 4))
    result = collection.query(
        query_texts=[query],
        n_results=fetch_k,
        include=["documents", "metadatas"],
    )

    documents: list[str] = result["documents"][0]
    metadatas: list[dict[str, Any]] = result["metadatas"][0]

    chunks: list[Chunk] = [
        _metadata_to_chunk(doc, meta) for doc, meta in zip(documents, metadatas)
    ]
    chunks = _diverse_chunks(chunks, top_k)

    # This app is for New York. Always include the NY Stay Covered page
    # when it is missing, so Chat does not describe only the federal rule
    # as New York's rule.
    if not any(c.source_id == _NY_SOURCE_ID for c in chunks):
        ny_result = collection.query(
            query_texts=[query],
            n_results=1,
            where={"source_id": {"$eq": _NY_SOURCE_ID}},
            include=["documents", "metadatas"],
        )
        ny_docs: list[str] = ny_result.get("documents", [[]])[0]
        ny_metas: list[dict[str, Any]] = ny_result.get("metadatas", [[]])[0]
        if ny_docs:
            ny_chunk = _metadata_to_chunk(ny_docs[0], ny_metas[0])
            chunks = [ny_chunk] + chunks
            chunks = chunks[:top_k]

    # For Spanish queries, also pull the top Spanish-source chunk.
    if _is_spanish(query):
        es_result = collection.query(
            query_texts=[query],
            n_results=1,
            where={"source_id": {"$eq": _SPANISH_SOURCE_ID}},
            include=["documents", "metadatas"],
        )
        es_docs: list[str] = es_result.get("documents", [[]])[0]
        es_metas: list[dict[str, Any]] = es_result.get("metadatas", [[]])[0]
        if es_docs:
            es_chunk = _metadata_to_chunk(es_docs[0], es_metas[0])
            # Prepend only if not already the first result from that source.
            already_present = any(c.source_id == _SPANISH_SOURCE_ID for c in chunks)
            if not already_present:
                chunks = [es_chunk] + chunks
                # Trim to top_k to keep the result set bounded.
                chunks = chunks[:top_k]

    return chunks
