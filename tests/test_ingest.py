"""tests/test_ingest.py — Unit tests for the ingestion pipeline.

Tests cover:
- load_sources: parses sources.yaml correctly
- chunk_document: returns chunks with required metadata keys
- chunk_document: page-filter removes chunks outside allowed pages
- chunk_document: metadata values match source spec
- _chunk_id: deterministic and unique across sources
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.ingest.ingest import (
    PAGE_FILTERS,
    SourceSpec,
    _chunk_id,
    chunk_document,
    load_sources,
)

# ---------------------------------------------------------------------------
# Helpers — fake Docling document / chunk objects
# ---------------------------------------------------------------------------


def _make_prov(page_no: int) -> SimpleNamespace:
    return SimpleNamespace(page_no=page_no)


def _make_doc_item(page_nos: list[int]) -> SimpleNamespace:
    return SimpleNamespace(prov=[_make_prov(p) for p in page_nos])


def _make_chunk(
    text: str, page_nos: list[int], headings: list[str] | None = None
) -> SimpleNamespace:
    """Build a minimal fake DocChunk that chunk_document can consume."""
    meta = SimpleNamespace(
        doc_items=[_make_doc_item(page_nos)],
        headings=headings or [],
    )
    return SimpleNamespace(text=text, meta=meta)


def _make_fake_doc(chunks: list[SimpleNamespace]) -> MagicMock:
    """Return a MagicMock document whose chunker iteration yields the given chunks."""
    return (
        chunks  # chunk_document calls chunker.chunk(doc), so doc is passed to chunker
    )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


SOURCES_YAML = Path(__file__).resolve().parent.parent / "data" / "sources.yaml"


@pytest.fixture()
def html_spec() -> SourceSpec:
    return SourceSpec(
        id="test-html-source",
        title="Test HTML Source",
        url="https://example.com/page",
        format="html",
        language="en",
        publisher="Test",
        date="2026-01-01",
    )


@pytest.fixture()
def pdf_spec() -> SourceSpec:
    return SourceSpec(
        id="test-pdf-source",
        title="Test PDF Source",
        url="https://example.com/doc.pdf",
        format="pdf",
        language="en",
        publisher="Test",
        date="2026-01-01",
        local_path="data/raw/fake.pdf",
    )


@pytest.fixture()
def filtered_spec() -> SourceSpec:
    """SourceSpec that uses the hr1 page filter (pages 225-226, 236-245)."""
    return SourceSpec(
        id="hr1-pl119-21-medicaid",
        title="HR1 Medicaid",
        url="https://example.com/hr1.pdf",
        format="pdf",
        language="en",
    )


# ---------------------------------------------------------------------------
# load_sources tests
# ---------------------------------------------------------------------------


class TestLoadSources:
    def test_loads_all_sources(self) -> None:
        sources = load_sources(SOURCES_YAML)
        assert len(sources) == 8

    def test_first_source_id(self) -> None:
        sources = load_sources(SOURCES_YAML)
        assert sources[0].id == "hr1-pl119-21-medicaid"

    def test_pdf_has_local_path(self) -> None:
        sources = load_sources(SOURCES_YAML)
        pdf_sources = [s for s in sources if s.format == "pdf"]
        for s in pdf_sources:
            assert s.local_path is not None, f"{s.id} PDF should have local_path"

    def test_html_local_path_exists(self) -> None:
        sources = load_sources(SOURCES_YAML)
        html_sources = [s for s in sources if s.format == "html"]
        assert html_sources, "expected at least one HTML source"
        repo_root = SOURCES_YAML.parent.parent
        for s in html_sources:
            assert s.local_path is not None, (
                f"{s.id} HTML should have local_path for offline ingest"
            )
            path = repo_root / s.local_path
            assert path.exists(), f"{s.id} local_path does not exist: {s.local_path}"

    def test_hr1_has_notes(self) -> None:
        sources = load_sources(SOURCES_YAML)
        hr1 = next(s for s in sources if s.id == "hr1-pl119-21-medicaid")
        assert hr1.notes is not None
        assert "225" in hr1.notes

    def test_bilingual_source_present(self) -> None:
        sources = load_sources(SOURCES_YAML)
        langs = {s.language for s in sources}
        assert "es" in langs, "Spanish source should be present"


# ---------------------------------------------------------------------------
# chunk_document tests
# ---------------------------------------------------------------------------


class TestChunkDocument:
    def _run_chunk(self, spec: SourceSpec, chunks: list[SimpleNamespace]) -> list[dict]:
        """Patch the chunker so it yields the provided fake chunks."""
        fake_chunker = MagicMock()
        fake_chunker.chunk.return_value = iter(chunks)
        with patch("src.ingest.ingest._make_chunker", return_value=fake_chunker):
            return chunk_document(doc=MagicMock(), spec=spec)

    def test_required_metadata_keys(self, html_spec: SourceSpec) -> None:
        chunks = [_make_chunk("Some policy text.", [1], headings=["Introduction"])]
        records = self._run_chunk(html_spec, chunks)
        assert len(records) == 1
        meta = records[0]["metadata"]
        for key in (
            "source_id",
            "title",
            "url",
            "language",
            "publisher",
            "date",
            "page",
            "section",
        ):
            assert key in meta, f"Missing metadata key: {key}"

    def test_metadata_values_match_spec(self, html_spec: SourceSpec) -> None:
        chunks = [_make_chunk("Policy text.", [5], headings=["Background"])]
        records = self._run_chunk(html_spec, chunks)
        meta = records[0]["metadata"]
        assert meta["source_id"] == html_spec.id
        assert meta["title"] == html_spec.title
        assert meta["url"] == html_spec.url
        assert meta["language"] == html_spec.language
        assert meta["publisher"] == html_spec.publisher
        assert meta["section"] == "Background"
        assert meta["page"] == "5"

    def test_multiple_pages_joined(self, pdf_spec: SourceSpec) -> None:
        chunks = [_make_chunk("Spans two pages.", [10, 11])]
        records = self._run_chunk(pdf_spec, chunks)
        assert records[0]["metadata"]["page"] == "10,11"

    def test_empty_text_chunk_skipped(self, html_spec: SourceSpec) -> None:
        chunks = [
            _make_chunk("   ", [1]),
            _make_chunk("Real content here.", [2]),
        ]
        records = self._run_chunk(html_spec, chunks)
        assert len(records) == 1
        assert records[0]["text"] == "Real content here."

    def test_no_headings_gives_empty_section(self, html_spec: SourceSpec) -> None:
        chunks = [_make_chunk("Some text.", [1], headings=[])]
        records = self._run_chunk(html_spec, chunks)
        assert records[0]["metadata"]["section"] == ""

    def test_text_preserved(self, html_spec: SourceSpec) -> None:
        text = "Medicaid work requirements apply to adults aged 19 to 64."
        chunks = [_make_chunk(text, [3])]
        records = self._run_chunk(html_spec, chunks)
        assert records[0]["text"] == text


# ---------------------------------------------------------------------------
# Page-filter tests
# ---------------------------------------------------------------------------


class TestPageFilter:
    """Verify that hr1 chunks outside pages 225-226 and 236-245 are dropped."""

    def _run_filtered(self, page_nos: list[int]) -> list[dict]:
        spec = SourceSpec(
            id="hr1-pl119-21-medicaid",
            title="HR1",
            url="https://example.com/hr1.pdf",
            format="pdf",
            language="en",
        )
        chunks = [_make_chunk("HR1 policy text.", page_nos)]
        fake_chunker = MagicMock()
        fake_chunker.chunk.return_value = iter(chunks)
        with patch("src.ingest.ingest._make_chunker", return_value=fake_chunker):
            return chunk_document(doc=MagicMock(), spec=spec)

    def test_page_225_kept(self) -> None:
        assert len(self._run_filtered([225])) == 1

    def test_page_226_kept(self) -> None:
        assert len(self._run_filtered([226])) == 1

    def test_page_236_kept(self) -> None:
        assert len(self._run_filtered([236])) == 1

    def test_page_245_kept(self) -> None:
        assert len(self._run_filtered([245])) == 1

    def test_page_227_dropped(self) -> None:
        assert len(self._run_filtered([227])) == 0

    def test_page_235_dropped(self) -> None:
        assert len(self._run_filtered([235])) == 0

    def test_page_1_dropped(self) -> None:
        assert len(self._run_filtered([1])) == 0

    def test_cross_boundary_chunk_kept_if_any_page_matches(self) -> None:
        # Chunk spans pages 224-225: page 225 is allowed → keep
        assert len(self._run_filtered([224, 225])) == 1

    def test_page_filter_config_correct(self) -> None:
        """Confirm the PAGE_FILTERS constant has the right pages."""
        allowed = PAGE_FILTERS["hr1-pl119-21-medicaid"]
        assert 225 in allowed
        assert 226 in allowed
        assert 236 in allowed
        assert 245 in allowed
        assert 227 not in allowed
        assert 235 not in allowed
        assert 246 not in allowed


# ---------------------------------------------------------------------------
# _chunk_id tests
# ---------------------------------------------------------------------------


class TestChunkId:
    def test_deterministic(self) -> None:
        assert _chunk_id("source-a", 0) == _chunk_id("source-a", 0)

    def test_different_index_different_id(self) -> None:
        assert _chunk_id("source-a", 0) != _chunk_id("source-a", 1)

    def test_different_source_different_id(self) -> None:
        assert _chunk_id("source-a", 5) != _chunk_id("source-b", 5)

    def test_returns_string(self) -> None:
        assert isinstance(_chunk_id("x", 0), str)
