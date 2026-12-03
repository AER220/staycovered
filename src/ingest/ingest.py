"""src/ingest/ingest.py — Docling-based ingestion pipeline.

Parses PDFs and HTML sources, chunks with HybridChunker, embeds with
ibm-granite/granite-embedding-278m-multilingual (via SentenceTransformer),
and stores chunks in a ChromaDB collection.

Usage (programmatic)::

    from src.ingest.ingest import ingest_sources
    chunk_counts = ingest_sources(sources, chroma_path)
"""

from __future__ import annotations

import hashlib
import logging
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from chromadb import PersistentClient
from chromadb.utils.embedding_functions import SentenceTransformerEmbeddingFunction
from docling.document_converter import DocumentConverter
from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
from transformers import AutoTokenizer

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

EMBED_MODEL = "ibm-granite/granite-embedding-278m-multilingual"
COLLECTION_NAME = "staycovered"
MAX_TOKENS = 500
CHROMA_BATCH_SIZE = 100

# Sources with page-range restrictions: {source_id: set_of_page_numbers}
PAGE_FILTERS: dict[str, set[int]] = {
    "hr1-pl119-21-medicaid": set(range(225, 227)) | set(range(236, 246)),
}


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class SourceSpec:
    """One entry from sources.yaml."""

    id: str
    title: str
    url: str
    format: str
    language: str
    local_path: str | None = None
    notes: str | None = None
    publisher: str | None = None
    date: str | None = None


def load_sources(yaml_path: str | Path) -> list[SourceSpec]:
    """Parse sources.yaml and return a list of SourceSpec objects."""
    with open(yaml_path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    specs = []
    for entry in data["sources"]:
        specs.append(
            SourceSpec(
                id=entry["id"],
                title=entry["title"],
                url=entry["url"],
                format=entry["format"],
                language=entry["language"],
                local_path=entry.get("local_path"),
                notes=entry.get("notes"),
                publisher=entry.get("publisher"),
                date=entry.get("date"),
            )
        )
    return specs


# ---------------------------------------------------------------------------
# Docling conversion helpers
# ---------------------------------------------------------------------------


def _convert_source(spec: SourceSpec, workspace_root: Path) -> Any | None:
    """Convert one source to a Docling DoclingDocument.

    For PDFs with a local_path the file is used directly.
    For HTML sources the URL is fetched by Docling.
    Returns None on failure (logs a warning).
    """
    converter = DocumentConverter()

    if spec.format == "pdf" and spec.local_path:
        pdf_path = workspace_root / spec.local_path
        if not pdf_path.exists():
            logger.warning("PDF not found, skipping: %s", pdf_path)
            return None
        try:
            result = converter.convert(str(pdf_path))
            return result.document
        except Exception as exc:  # noqa: BLE001
            logger.warning("Docling failed for %s: %s", spec.id, exc)
            return None

    # HTML or PDF-via-URL
    try:
        result = converter.convert(spec.url)
        return result.document
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to fetch/convert %s (%s): %s", spec.id, spec.url, exc)
        return None


# ---------------------------------------------------------------------------
# Chunking
# ---------------------------------------------------------------------------


def _page_numbers_for_chunk(chunk: Any) -> list[int]:
    """Return the unique page numbers referenced by a DocChunk."""
    pages: set[int] = set()
    for item in chunk.meta.doc_items:
        for prov in item.prov:
            pages.add(prov.page_no)
    return sorted(pages)


def _make_chunker() -> HybridChunker:
    """Build a HybridChunker with granite tokenizer, 500-token window."""
    hf_tok = AutoTokenizer.from_pretrained(EMBED_MODEL)
    tokenizer = HuggingFaceTokenizer(tokenizer=hf_tok, max_tokens=MAX_TOKENS)
    return HybridChunker(tokenizer=tokenizer)


def chunk_document(
    doc: Any,
    spec: SourceSpec,
) -> list[dict[str, Any]]:
    """Chunk a Docling document and return a list of chunk dicts.

    Each dict has ``text`` and ``metadata`` keys.
    metadata fields: source_id, title, url, language, publisher, date, page, section.
    """
    chunker = _make_chunker()
    page_filter = PAGE_FILTERS.get(spec.id)

    records: list[dict[str, Any]] = []
    for chunk in chunker.chunk(doc):
        text = chunk.text.strip()
        if not text:
            continue

        pages = _page_numbers_for_chunk(chunk)

        # Apply page-range filter if configured for this source
        if page_filter is not None:
            if not pages or not any(p in page_filter for p in pages):
                continue

        # Section heading: take first heading from meta, fall back to ""
        headings = chunk.meta.headings or []
        section = headings[0] if headings else ""

        page_str = ",".join(str(p) for p in pages) if pages else ""

        metadata: dict[str, str] = {
            "source_id": spec.id,
            "title": spec.title,
            "url": spec.url,
            "language": spec.language,
            "publisher": spec.publisher or "",
            "date": spec.date or "",
            "page": page_str,
            "section": section,
        }
        records.append({"text": text, "metadata": metadata})

    return records


# ---------------------------------------------------------------------------
# ChromaDB write
# ---------------------------------------------------------------------------


def _chunk_id(source_id: str, index: int) -> str:
    raw = f"{source_id}::{index}"
    return hashlib.sha1(raw.encode()).hexdigest()


def write_to_chroma(
    records: list[dict[str, Any]],
    chroma_path: str | Path,
) -> None:
    """Upsert chunk records into the persistent ChromaDB collection."""
    ef = SentenceTransformerEmbeddingFunction(model_name=EMBED_MODEL)
    client = PersistentClient(path=str(chroma_path))
    collection = client.get_or_create_collection(
        name=COLLECTION_NAME,
        embedding_function=ef,
    )

    for batch_start in range(0, len(records), CHROMA_BATCH_SIZE):
        batch = records[batch_start : batch_start + CHROMA_BATCH_SIZE]
        ids = [_chunk_id(r["metadata"]["source_id"], batch_start + i) for i, r in enumerate(batch)]
        texts = [r["text"] for r in batch]
        metadatas = [r["metadata"] for r in batch]
        collection.upsert(ids=ids, documents=texts, metadatas=metadatas)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def ingest_sources(
    sources: list[SourceSpec],
    chroma_path: str | Path,
    workspace_root: Path | None = None,
) -> dict[str, int]:
    """Ingest all sources and return {source_id: chunk_count}."""
    if workspace_root is None:
        workspace_root = Path.cwd()

    counts: dict[str, int] = {}
    for spec in sources:
        logger.info("Processing source: %s", spec.id)
        doc = _convert_source(spec, workspace_root)
        if doc is None:
            logger.warning("Skipping source (conversion failed): %s", spec.id)
            counts[spec.id] = 0
            continue

        records = chunk_document(doc, spec)
        logger.info("  %d chunks from %s", len(records), spec.id)

        if records:
            write_to_chroma(records, chroma_path)

        counts[spec.id] = len(records)

    return counts
