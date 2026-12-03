"""tests/test_rag.py — Tests for the RAG retriever and LLM client.

Retriever tests:
- retrieve() returns a list of Chunk objects with the expected fields.
- retrieve() with a Spanish query also prepends a Spanish-source chunk.
- retrieve() deduplicates if the Spanish source was already in top-K results.

LLM client tests (all HTTP calls are mocked — no live LLM is ever contacted):
- generate() with provider=watsonx calls watsonx.ai and returns backup_mode=False.
- generate() with provider=ollama calls Ollama and returns backup_mode=False.
- generate() with provider=auto falls back to Ollama on watsonx timeout,
  returns backup_mode=True.
- generate() with provider=auto falls back to Ollama on HTTP 5xx,
  returns backup_mode=True.
- generate() with provider=auto succeeds via watsonx when no error occurs,
  returns backup_mode=False.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import httpx
import pytest

from src.llm.client import GenerateResult, generate
from src.rag.retriever import Chunk, _is_spanish, retrieve

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_chunk_data(
    text: str = "Policy text.",
    source_id: str = "cms-ifc-2454",
    title: str = "CMS Rule",
    url: str = "https://example.com/cms",
    page: str = "5",
    section: str = "Background",
) -> dict:
    return {
        "text": text,
        "metadata": {
            "source_id": source_id,
            "title": title,
            "url": url,
            "page": page,
            "section": section,
        },
    }


def _mock_collection(
    primary_items: list[dict],
    es_items: list[dict] | None = None,
) -> MagicMock:
    """Return a mock Chroma collection.

    *primary_items* is returned on the first ``query`` call (the main
    semantic search).  *es_items* is returned on the second call (the
    Spanish source filter).  Pass ``None`` to have the ES query return
    an empty result.
    """
    col = MagicMock()

    def _query(query_texts, n_results, include, where=None):  # noqa: ARG001
        if where is not None:
            # Spanish-source filtered query
            items = es_items or []
            return {
                "documents": [[i["text"] for i in items]],
                "metadatas": [[i["metadata"] for i in items]],
            }
        return {
            "documents": [[i["text"] for i in primary_items]],
            "metadatas": [[i["metadata"] for i in primary_items]],
        }

    col.query.side_effect = _query
    return col


# ---------------------------------------------------------------------------
# _is_spanish unit tests
# ---------------------------------------------------------------------------


class TestIsSpanish:
    def test_english_question_is_false(self) -> None:
        assert not _is_spanish("Do I need to work 80 hours per month?")

    def test_spanish_question_is_true(self) -> None:
        assert _is_spanish("¿Necesito trabajar 80 horas para mantener mi cobertura?")

    def test_spanish_function_word_pair(self) -> None:
        # Two function words alone should be enough (no Unicode marker needed).
        assert _is_spanish("necesito para")

    def test_empty_string_is_false(self) -> None:
        assert not _is_spanish("")

    def test_english_medicaid_hours_is_false(self) -> None:
        # Content words removed from the list must not trigger detection.
        assert not _is_spanish("Do I need 80 hours a month to keep my Medicaid?")

    def test_spanish_unicode_marker_is_true(self) -> None:
        """Sentence with ¿ must be detected as Spanish regardless of other words."""
        assert _is_spanish("¿Cuántas horas necesito para mi Medicaid?")


# ---------------------------------------------------------------------------
# retrieve() tests
# ---------------------------------------------------------------------------


class TestRetrieve:
    def _run(
        self,
        query: str,
        primary: list[dict],
        es_items: list[dict] | None = None,
        top_k: int = 5,
    ) -> list[Chunk]:
        col = _mock_collection(primary, es_items)
        with patch("src.rag.retriever._get_collection", return_value=col):
            return retrieve(query, top_k=top_k)

    def test_returns_chunk_objects(self) -> None:
        primary = [_make_chunk_data()]
        chunks = self._run("What are the work requirements?", primary)
        assert len(chunks) == 1
        assert isinstance(chunks[0], Chunk)

    def test_chunk_fields_populated(self) -> None:
        primary = [
            _make_chunk_data(
                text="Medicaid members must complete 80 hours.",
                source_id="cms-ifc-2454",
                title="CMS Rule",
                url="https://example.com/cms",
                page="12",
                section="Community Engagement",
            )
        ]
        chunks = self._run("work hours requirement", primary)
        c = chunks[0]
        assert c.text == "Medicaid members must complete 80 hours."
        assert c.source_id == "cms-ifc-2454"
        assert c.title == "CMS Rule"
        assert c.url == "https://example.com/cms"
        assert c.page == "12"
        assert c.section == "Community Engagement"

    def test_multiple_chunks_returned(self) -> None:
        primary = [_make_chunk_data(text=f"Chunk {i}") for i in range(3)]
        chunks = self._run("requirements", primary)
        assert len(chunks) == 3

    def test_spanish_query_prepends_spanish_source(self) -> None:
        """When query is Spanish the Spanish source chunk appears first."""
        primary = [
            _make_chunk_data(source_id="cms-ifc-2454"),
            _make_chunk_data(source_id="hr1-pl119-21-medicaid"),
        ]
        es_items = [
            _make_chunk_data(
                text="Texto en español sobre requisitos.",
                source_id="nysoh-fact-sheet-es",
                title="Hoja informativa",
                url="https://example.com/es",
                page="1",
                section="Requisitos",
            )
        ]
        chunks = self._run(
            "¿Cuántas horas necesito trabajar para mantener mi cobertura?",
            primary,
            es_items=es_items,
        )
        assert chunks[0].source_id == "nysoh-fact-sheet-es"
        assert chunks[0].text == "Texto en español sobre requisitos."

    def test_spanish_query_no_duplicate_spanish_source(self) -> None:
        """If the Spanish source is already in primary results, don't prepend."""
        primary = [
            _make_chunk_data(source_id="nysoh-fact-sheet-es", text="Spanish chunk."),
            _make_chunk_data(source_id="cms-ifc-2454"),
        ]
        es_items = [
            _make_chunk_data(source_id="nysoh-fact-sheet-es", text="Spanish chunk.")
        ]
        chunks = self._run("¿Cuántas horas necesito?", primary, es_items=es_items)
        # Spanish source should appear exactly once
        es_chunks = [c for c in chunks if c.source_id == "nysoh-fact-sheet-es"]
        assert len(es_chunks) == 1

    def test_spanish_query_no_es_source_in_index(self) -> None:
        """If no ES chunk is found, return only the primary results."""
        primary = [_make_chunk_data(source_id="cms-ifc-2454")]
        chunks = self._run("¿Cuántas horas necesito?", primary, es_items=[])
        assert len(chunks) == 1
        assert chunks[0].source_id == "cms-ifc-2454"

    def test_english_query_no_spanish_source_added(self) -> None:
        """English queries must not trigger the Spanish source injection."""
        primary = [_make_chunk_data(source_id="cms-ifc-2454")]
        es_items = [_make_chunk_data(source_id="nysoh-fact-sheet-es")]
        col = _mock_collection(primary, es_items)
        with patch("src.rag.retriever._get_collection", return_value=col):
            chunks = retrieve("What are the work requirements?", top_k=5)
        # Only the primary semantic query should have been called (once)
        assert all(c.source_id != "nysoh-fact-sheet-es" for c in chunks)
        # The collection was queried exactly once (no Spanish filter query)
        assert col.query.call_count == 1

    def test_top_k_respected_after_es_injection(self) -> None:
        """After injecting a Spanish chunk, total results must not exceed top_k."""
        primary = [_make_chunk_data(source_id=f"src-{i}") for i in range(5)]
        es_items = [_make_chunk_data(source_id="nysoh-fact-sheet-es")]
        chunks = self._run("¿Necesito trabajar?", primary, es_items=es_items, top_k=5)
        assert len(chunks) <= 5


# ---------------------------------------------------------------------------
# LLM client tests — all HTTP calls are mocked
# ---------------------------------------------------------------------------


def _make_response(
    body_bytes: bytes, status: int = 200, url: str = "http://mock"
) -> httpx.Response:
    """Build an httpx.Response with a bound request so raise_for_status() works."""
    req = httpx.Request("POST", url)
    resp = httpx.Response(
        status,
        content=body_bytes,
        headers={"content-type": "application/json"},
        request=req,
    )
    return resp


def _make_watsonx_response(text: str) -> httpx.Response:
    """Fake a successful watsonx.ai JSON response."""
    import json

    body = json.dumps({"results": [{"generated_text": text}]})
    return _make_response(body.encode(), url="https://us-south.ml.cloud.ibm.com/mock")


def _make_ollama_response(text: str) -> httpx.Response:
    """Fake a successful Ollama JSON response."""
    import json

    body = json.dumps({"response": text})
    return _make_response(body.encode(), url="http://localhost:11434/api/generate")


_SAMPLE_CHUNKS = [
    Chunk(
        text="Members must complete 80 hours per month.",
        source_id="cms-ifc-2454",
        title="CMS Rule",
        url="https://example.com/cms",
        page="12",
        section="Community Engagement",
    )
]


class TestGenerateWatsonx:
    def test_watsonx_provider_calls_watsonx(self) -> None:
        wx_resp = _make_watsonx_response("You need 80 hours. [SOURCE:cms-ifc-2454]")
        with (
            patch("src.config.settings.LLM_PROVIDER", "watsonx"),
            patch("src.llm.client.get_access_token", return_value="test-token"),
            patch("src.llm.client.httpx.Client") as mock_client_cls,
        ):
            mock_client = MagicMock()
            mock_client_cls.return_value.__enter__.return_value = mock_client
            mock_client.post.return_value = wx_resp
            result = generate("How many hours?", _SAMPLE_CHUNKS)

        assert result.backup_mode is False
        assert "80 hours" in result.text

    def test_watsonx_provider_raises_on_error(self) -> None:
        """When provider=watsonx and the call fails, the exception must propagate."""
        with (
            patch("src.config.settings.LLM_PROVIDER", "watsonx"),
            patch("src.llm.client.get_access_token", return_value="test-token"),
            patch("src.llm.client.httpx.Client") as mock_client_cls,
        ):
            mock_client = MagicMock()
            mock_client_cls.return_value.__enter__.return_value = mock_client
            mock_client.post.side_effect = httpx.ConnectError("refused")
            with pytest.raises(httpx.ConnectError):
                generate("How many hours?", _SAMPLE_CHUNKS)


class TestGenerateOllama:
    def test_ollama_provider_calls_ollama(self) -> None:
        ol_resp = _make_ollama_response("You need 80 hours. [SOURCE:cms-ifc-2454]")
        with (
            patch("src.config.settings.LLM_PROVIDER", "ollama"),
            patch("src.llm.client.httpx.Client") as mock_client_cls,
        ):
            mock_client = MagicMock()
            mock_client_cls.return_value.__enter__.return_value = mock_client
            mock_client.post.return_value = ol_resp
            result = generate("How many hours?", _SAMPLE_CHUNKS)

        assert result.backup_mode is False
        assert "80 hours" in result.text


class TestGenerateAutoFallback:
    def test_auto_uses_watsonx_on_success(self) -> None:
        wx_resp = _make_watsonx_response("80 hours required. [SOURCE:cms-ifc-2454]")
        with (
            patch("src.config.settings.LLM_PROVIDER", "auto"),
            patch("src.llm.client.get_access_token", return_value="test-token"),
            patch("src.llm.client.httpx.Client") as mock_client_cls,
        ):
            mock_client = MagicMock()
            mock_client_cls.return_value.__enter__.return_value = mock_client
            mock_client.post.return_value = wx_resp
            result = generate("How many hours?", _SAMPLE_CHUNKS)

        assert result.backup_mode is False
        assert "80 hours" in result.text

    def test_auto_falls_back_on_timeout(self) -> None:
        """On watsonx timeout, Ollama is called and backup_mode=True."""
        ol_resp = _make_ollama_response("Fallback answer. [SOURCE:cms-ifc-2454]")

        call_count = 0

        def _mock_post(url, **kwargs):  # noqa: ARG001
            nonlocal call_count
            call_count += 1
            if "ml.cloud.ibm.com" in url:
                raise httpx.TimeoutException("timed out")
            return ol_resp

        with (
            patch("src.config.settings.LLM_PROVIDER", "auto"),
            patch("src.llm.client.get_access_token", return_value="test-token"),
            patch("src.llm.client.httpx.Client") as mock_client_cls,
        ):
            mock_client = MagicMock()
            mock_client_cls.return_value.__enter__.return_value = mock_client
            mock_client.post.side_effect = _mock_post
            result = generate("How many hours?", _SAMPLE_CHUNKS)

        assert result.backup_mode is True
        assert "Fallback answer" in result.text

    def test_auto_falls_back_on_connect_error(self) -> None:
        """On watsonx connection error, Ollama is called and backup_mode=True."""
        ol_resp = _make_ollama_response("Fallback answer. [SOURCE:cms-ifc-2454]")

        def _mock_post(url, **kwargs):  # noqa: ARG001
            if "ml.cloud.ibm.com" in url:
                raise httpx.ConnectError("refused")
            return ol_resp

        with (
            patch("src.config.settings.LLM_PROVIDER", "auto"),
            patch("src.llm.client.get_access_token", return_value="test-token"),
            patch("src.llm.client.httpx.Client") as mock_client_cls,
        ):
            mock_client = MagicMock()
            mock_client_cls.return_value.__enter__.return_value = mock_client
            mock_client.post.side_effect = _mock_post
            result = generate("How many hours?", _SAMPLE_CHUNKS)

        assert result.backup_mode is True

    def test_auto_falls_back_on_http_5xx(self) -> None:
        """On watsonx HTTP 5xx, Ollama is called and backup_mode=True."""
        ol_resp = _make_ollama_response("Fallback answer. [SOURCE:cms-ifc-2454]")

        def _mock_post(url, **kwargs):  # noqa: ARG001
            if "ml.cloud.ibm.com" in url:
                resp = httpx.Response(503, content=b"Service Unavailable")
                raise httpx.HTTPStatusError("503", request=MagicMock(), response=resp)
            return ol_resp

        with (
            patch("src.config.settings.LLM_PROVIDER", "auto"),
            patch("src.llm.client.get_access_token", return_value="test-token"),
            patch("src.llm.client.httpx.Client") as mock_client_cls,
        ):
            mock_client = MagicMock()
            mock_client_cls.return_value.__enter__.return_value = mock_client
            mock_client.post.side_effect = _mock_post
            result = generate("How many hours?", _SAMPLE_CHUNKS)

        assert result.backup_mode is True


# ---------------------------------------------------------------------------
# GenerateResult dataclass
# ---------------------------------------------------------------------------


class TestGenerateResult:
    def test_default_backup_mode_is_false(self) -> None:
        r = GenerateResult(text="hello")
        assert r.backup_mode is False

    def test_backup_mode_true(self) -> None:
        r = GenerateResult(text="hello", backup_mode=True)
        assert r.backup_mode is True


# ---------------------------------------------------------------------------
# Empty API key behaviour in generate()
# ---------------------------------------------------------------------------


class TestGenerateEmptyApiKey:
    def test_auto_empty_key_falls_back_to_ollama(self) -> None:
        """With provider=auto and no API key, generate() must not POST to IAM,
        must call Ollama, and must set backup_mode=True."""
        ol_resp = _make_ollama_response("Fallback answer.")

        with (
            patch("src.config.settings.LLM_PROVIDER", "auto"),
            patch("src.config.settings.WATSONX_API_KEY", ""),
            patch("src.llm.client.httpx.Client") as mock_client_cls,
        ):
            mock_client = MagicMock()
            mock_client_cls.return_value.__enter__.return_value = mock_client
            # Only Ollama URL gets called; watsonx URL raises ValueError before POST
            mock_client.post.return_value = ol_resp
            result = generate("How many hours?", _SAMPLE_CHUNKS)

        assert result.backup_mode is True
        assert "Fallback answer" in result.text
        # Confirm no call was made to the IAM or watsonx URL
        for call in mock_client.post.call_args_list:
            url = call[0][0] if call[0] else call.kwargs.get("url", "")
            assert "iam.cloud.ibm.com" not in url
            assert "ml.cloud.ibm.com" not in url

    def test_watsonx_empty_key_raises_value_error(self) -> None:
        """With provider=watsonx and no API key, generate() must raise ValueError."""
        with (
            patch("src.config.settings.LLM_PROVIDER", "watsonx"),
            patch("src.config.settings.WATSONX_API_KEY", ""),
        ):
            with pytest.raises(ValueError, match="WATSONX_API_KEY"):
                generate("How many hours?", _SAMPLE_CHUNKS)
