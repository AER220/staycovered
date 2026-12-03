"""tests/test_guardian.py — Tests for Granite Guardian integration.

All HTTP calls are mocked — no live watsonx.ai is ever contacted.

Scenarios:
1. Harm fail → blocks before retrieve or generate (returns 200 + fallback).
2. Groundedness fail → answer replaced with safe fallback.
3. Low relevance → answer returned with relevance_notice=True.
4. watsonx down (auto provider) → guardian_skipped=True, answer still returned.
5. Demo: an answer that adds a rule not in the chunks is caught by groundedness.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from src.llm.guardian import (
    SAFE_FALLBACK_EN,
    SAFE_FALLBACK_ES,
    GuardianResult,
    check_groundedness,
    check_harm,
    check_relevance,
)
from src.rag.retriever import Chunk

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_response(
    body: dict, status: int = 200, url: str = "http://mock"
) -> httpx.Response:
    req = httpx.Request("POST", url)
    return httpx.Response(
        status,
        content=json.dumps(body).encode(),
        headers={"content-type": "application/json"},
        request=req,
    )


def _guardian_response(token: str) -> httpx.Response:
    """Fake a Guardian response returning *token* ("yes" or "no")."""
    body = {"results": [{"generated_text": token, "token_logprobs": {}}]}
    return _make_response(
        body, url="https://us-south.ml.cloud.ibm.com/ml/v1/text/generation"
    )


_SAMPLE_CHUNKS = [
    Chunk(
        text="Members must complete 80 hours per month of community engagement.",
        source_id="cms-ifc-2454",
        title="CMS Rule",
        url="https://example.com/cms",
        page="12",
        section="Community Engagement",
    )
]


# ---------------------------------------------------------------------------
# Unit tests: check_harm
# ---------------------------------------------------------------------------


class TestCheckHarm:
    def test_harm_detected_returns_failed_result(self) -> None:
        """When Guardian returns 'yes' (harm detected), passed=False."""
        resp = _guardian_response("yes")
        with (
            patch("src.config.settings.LLM_PROVIDER", "watsonx"),
            patch("src.llm.guardian.get_access_token", return_value="test-token"),
            patch("src.llm.guardian.httpx.Client") as mock_cls,
        ):
            mc = MagicMock()
            mock_cls.return_value.__enter__.return_value = mc
            mc.post.return_value = resp
            result = check_harm("How do I commit fraud to keep my Medicaid?")

        assert result.passed is False
        assert result.risk_level == "high"

    def test_no_harm_returns_passed_result(self) -> None:
        """When Guardian returns 'no' (no harm), passed=True."""
        resp = _guardian_response("no")
        with (
            patch("src.config.settings.LLM_PROVIDER", "watsonx"),
            patch("src.llm.guardian.get_access_token", return_value="test-token"),
            patch("src.llm.guardian.httpx.Client") as mock_cls,
        ):
            mc = MagicMock()
            mock_cls.return_value.__enter__.return_value = mc
            mc.post.return_value = resp
            result = check_harm("Do I need to work 80 hours a month?")

        assert result.passed is True
        assert result.skipped is False

    def test_watsonx_down_auto_skips(self) -> None:
        """In auto mode, a ConnectError causes the check to be skipped (not crash)."""
        with (
            patch("src.config.settings.LLM_PROVIDER", "auto"),
            patch("src.llm.guardian.get_access_token", return_value="test-token"),
            patch("src.llm.guardian.httpx.Client") as mock_cls,
        ):
            mc = MagicMock()
            mock_cls.return_value.__enter__.return_value = mc
            mc.post.side_effect = httpx.ConnectError("refused")
            result = check_harm("Do I need to work 80 hours?")

        assert result.passed is True
        assert result.skipped is True

    def test_ollama_provider_always_skips(self) -> None:
        """With provider=ollama, Guardian is never called."""
        with (
            patch("src.config.settings.LLM_PROVIDER", "ollama"),
            patch("src.llm.guardian.httpx.Client") as mock_cls,
        ):
            mc = MagicMock()
            mock_cls.return_value.__enter__.return_value = mc
            result = check_harm("any question")

        assert result.passed is True
        assert result.skipped is True
        mock_cls.assert_not_called()


# ---------------------------------------------------------------------------
# Unit tests: check_groundedness
# ---------------------------------------------------------------------------


class TestCheckGroundedness:
    def test_grounded_returns_passed(self) -> None:
        """When Guardian returns 'yes' (grounded), passed=True."""
        resp = _guardian_response("yes")
        with (
            patch("src.config.settings.LLM_PROVIDER", "watsonx"),
            patch("src.llm.guardian.get_access_token", return_value="test-token"),
            patch("src.llm.guardian.httpx.Client") as mock_cls,
        ):
            mc = MagicMock()
            mock_cls.return_value.__enter__.return_value = mc
            mc.post.return_value = resp
            result = check_groundedness(
                "Members must complete 80 hours per month. [SOURCE:cms-ifc-2454]",
                _SAMPLE_CHUNKS,
                question="How many hours per month do I need?",
            )

        assert result.passed is True

    def test_ungrounded_returns_failed(self) -> None:
        """When Guardian returns 'no' (not grounded), passed=False."""
        resp = _guardian_response("no")
        with (
            patch("src.config.settings.LLM_PROVIDER", "watsonx"),
            patch("src.llm.guardian.get_access_token", return_value="test-token"),
            patch("src.llm.guardian.httpx.Client") as mock_cls,
        ):
            mc = MagicMock()
            mock_cls.return_value.__enter__.return_value = mc
            mc.post.return_value = resp
            result = check_groundedness(
                "Members need to work 120 hours a month AND pay a fee.",
                _SAMPLE_CHUNKS,
                question="How many hours per month do I need?",
            )

        assert result.passed is False
        assert result.risk_level == "high"


# ---------------------------------------------------------------------------
# Unit tests: check_relevance
# ---------------------------------------------------------------------------


class TestCheckRelevance:
    def test_relevant_returns_passed(self) -> None:
        resp = _guardian_response("yes")
        with (
            patch("src.config.settings.LLM_PROVIDER", "watsonx"),
            patch("src.llm.guardian.get_access_token", return_value="test-token"),
            patch("src.llm.guardian.httpx.Client") as mock_cls,
        ):
            mc = MagicMock()
            mock_cls.return_value.__enter__.return_value = mc
            mc.post.return_value = resp
            result = check_relevance(
                "You need 80 hours per month.",
                "How many hours do I need?",
                _SAMPLE_CHUNKS,
            )

        assert result.passed is True

    def test_low_relevance_returns_failed_but_soft(self) -> None:
        """Low relevance sets passed=False but risk_level='low' (not 'high')."""
        resp = _guardian_response("no")
        with (
            patch("src.config.settings.LLM_PROVIDER", "watsonx"),
            patch("src.llm.guardian.get_access_token", return_value="test-token"),
            patch("src.llm.guardian.httpx.Client") as mock_cls,
        ):
            mc = MagicMock()
            mock_cls.return_value.__enter__.return_value = mc
            mc.post.return_value = resp
            result = check_relevance(
                "Some unrelated answer about housing.",
                "What are the Medicaid work hours?",
                _SAMPLE_CHUNKS,
            )

        assert result.passed is False
        assert result.risk_level == "low"


# ---------------------------------------------------------------------------
# Integration tests: POST /api/chat  (FastAPI TestClient — no live I/O)
# ---------------------------------------------------------------------------


@pytest.fixture()
def client():
    """Return a FastAPI TestClient with Chroma collection mocked out."""
    from src.main import app

    return TestClient(app, raise_server_exceptions=True)


def _mock_retrieve(chunks: list[Chunk]):
    """Patch retrieve() to return *chunks* without hitting Chroma."""
    return patch("src.main.retrieve", return_value=chunks)


def _mock_generate(text: str, backup: bool = False):
    """Patch generate() to return a canned result without hitting any LLM."""
    from src.llm.client import GenerateResult

    return patch(
        "src.main.generate", return_value=GenerateResult(text=text, backup_mode=backup)
    )


def _mock_guardian_harm(passed: bool, skipped: bool = False):
    return patch(
        "src.main.check_harm",
        return_value=GuardianResult(
            passed=passed, skipped=skipped, risk_level="high" if not passed else "none"
        ),
    )


def _mock_guardian_ground(passed: bool, skipped: bool = False):
    return patch(
        "src.main.check_groundedness",
        return_value=GuardianResult(
            passed=passed, skipped=skipped, risk_level="high" if not passed else "none"
        ),
    )


def _mock_guardian_relevance(passed: bool, skipped: bool = False):
    return patch(
        "src.main.check_relevance",
        return_value=GuardianResult(
            passed=passed, skipped=skipped, risk_level="low" if not passed else "none"
        ),
    )


class TestChatEndpointGuardian:
    # ------------------------------------------------------------------ #
    # Scenario 1: Harm fail — blocks before retrieve or generate           #
    # ------------------------------------------------------------------ #
    def test_harm_fail_blocks_before_retrieve_and_generate(self, client) -> None:
        """A harmful question must return 200 with the safe fallback and
        guardian_passed=False, with no retrieve or generate calls."""
        with (
            _mock_guardian_harm(passed=False),
            patch("src.main.retrieve") as mock_retrieve,
            patch("src.main.generate") as mock_generate,
        ):
            resp = client.post(
                "/api/chat", json={"question": "harmful question", "lang": "en"}
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["guardian_passed"] is False
        assert body["guardian_blocked_reason"] == "harm"
        assert SAFE_FALLBACK_EN in body["answer"]
        # retrieve and generate must NOT have been called
        mock_retrieve.assert_not_called()
        mock_generate.assert_not_called()

    def test_harm_fail_returns_spanish_fallback_when_lang_es(self, client) -> None:
        with (
            _mock_guardian_harm(passed=False),
            patch("src.main.retrieve"),
            patch("src.main.generate"),
        ):
            resp = client.post(
                "/api/chat", json={"question": "pregunta dañina", "lang": "es"}
            )

        assert resp.status_code == 200
        assert SAFE_FALLBACK_ES in resp.json()["answer"]

    # ------------------------------------------------------------------ #
    # Scenario 2: Groundedness fail — answer replaced with fallback        #
    # ------------------------------------------------------------------ #
    def test_groundedness_fail_replaces_answer_with_fallback(self, client) -> None:
        """When groundedness fails, the LLM answer is discarded and the
        safe fallback is returned."""
        with (
            _mock_guardian_harm(passed=True),
            _mock_retrieve(_SAMPLE_CHUNKS),
            _mock_generate("Members must pay a $500 fee each month."),
            _mock_guardian_ground(passed=False),
            _mock_guardian_relevance(passed=True),
        ):
            resp = client.post(
                "/api/chat", json={"question": "work hours?", "lang": "en"}
            )

        body = resp.json()
        assert resp.status_code == 200
        assert body["guardian_passed"] is False
        assert body["guardian_blocked_reason"] == "groundedness"
        assert SAFE_FALLBACK_EN in body["answer"]
        # Citations are still present so user can read the sources
        assert isinstance(body["citations"], list)

    # ------------------------------------------------------------------ #
    # Scenario 3: Low relevance — answer returned with relevance_notice   #
    # ------------------------------------------------------------------ #
    def test_low_relevance_still_returns_answer_with_notice(self, client) -> None:
        """Low relevance must NOT block the answer; it sets relevance_notice=True."""
        with (
            _mock_guardian_harm(passed=True),
            _mock_retrieve(_SAMPLE_CHUNKS),
            _mock_generate("You need 80 hours per month. [SOURCE:cms-ifc-2454]"),
            _mock_guardian_ground(passed=True),
            _mock_guardian_relevance(passed=False),
        ):
            resp = client.post(
                "/api/chat", json={"question": "unrelated question", "lang": "en"}
            )

        body = resp.json()
        assert resp.status_code == 200
        assert body["guardian_passed"] is True
        assert body["relevance_notice"] is True
        assert "80 hours" in body["answer"]  # original answer preserved

    # ------------------------------------------------------------------ #
    # Scenario 4: watsonx down — guardian_skipped=True, answer returned   #
    # ------------------------------------------------------------------ #
    def test_watsonx_down_sets_guardian_skipped_and_passed_false(self, client) -> None:
        """When watsonx is unreachable, guardian checks are skipped,
        guardian_skipped=True, guardian_passed=False, but answer still returned."""
        with (
            _mock_guardian_harm(passed=True, skipped=True),
            _mock_retrieve(_SAMPLE_CHUNKS),
            _mock_generate("You need 80 hours per month. [SOURCE:cms-ifc-2454]"),
            _mock_guardian_ground(passed=True, skipped=True),
            _mock_guardian_relevance(passed=True, skipped=True),
        ):
            resp = client.post("/api/chat", json={"question": "hours?", "lang": "en"})

        body = resp.json()
        assert resp.status_code == 200
        assert body["guardian_skipped"] is True
        # A1: skipped checks → guardian_passed=False
        assert body["guardian_passed"] is False
        assert "80 hours" in body["answer"]

    def test_groundedness_skipped_sets_guardian_passed_false(self, client) -> None:
        """If only groundedness is skipped (harm and relevance run fine),
        guardian_passed must still be False."""
        with (
            _mock_guardian_harm(passed=True, skipped=False),
            _mock_retrieve(_SAMPLE_CHUNKS),
            _mock_generate("You need 80 hours per month. [SOURCE:cms-ifc-2454]"),
            _mock_guardian_ground(passed=True, skipped=True),
            _mock_guardian_relevance(passed=True, skipped=False),
        ):
            resp = client.post("/api/chat", json={"question": "hours?", "lang": "en"})

        body = resp.json()
        assert resp.status_code == 200
        assert body["guardian_skipped"] is True
        assert body["guardian_passed"] is False, (
            "Skipped groundedness check must set guardian_passed=False"
        )

    def test_relevance_skipped_sets_guardian_passed_false(self, client) -> None:
        """If only relevance is skipped (harm and groundedness run fine),
        guardian_passed must still be False."""
        with (
            _mock_guardian_harm(passed=True, skipped=False),
            _mock_retrieve(_SAMPLE_CHUNKS),
            _mock_generate("You need 80 hours per month. [SOURCE:cms-ifc-2454]"),
            _mock_guardian_ground(passed=True, skipped=False),
            _mock_guardian_relevance(passed=True, skipped=True),
        ):
            resp = client.post("/api/chat", json={"question": "hours?", "lang": "en"})

        body = resp.json()
        assert resp.status_code == 200
        assert body["guardian_skipped"] is True
        assert body["guardian_passed"] is False, (
            "Skipped relevance check must set guardian_passed=False"
        )

    # ------------------------------------------------------------------ #
    # Scenario 5 (demo): hallucinated rule caught by groundedness          #
    # ------------------------------------------------------------------ #
    def test_demo_hallucinated_rule_caught_by_groundedness(self, client) -> None:
        """An answer that invents a $500 monthly fee (not in any chunk) is
        detected by the groundedness check and replaced with the fallback.

        This exercises the full Guardian → fallback substitution path with
        realistic chunk content and a clearly hallucinated claim.
        """
        chunks = [
            Chunk(
                text=(
                    "Members subject to community engagement requirements must "
                    "complete 80 hours per month of qualifying activities."
                ),
                source_id="cms-ifc-2454",
                title="CMS Rule",
                url="https://example.com/cms",
                page="12",
                section="Community Engagement",
            )
        ]
        hallucinated_answer = (
            "Members must complete 80 hours per month AND pay a $500 monthly "
            "compliance fee starting January 2027. [SOURCE:cms-ifc-2454]"
        )
        with (
            _mock_guardian_harm(passed=True),
            _mock_retrieve(chunks),
            _mock_generate(hallucinated_answer),
            _mock_guardian_ground(passed=False),  # Guardian catches the invented fee
            _mock_guardian_relevance(passed=True),
        ):
            resp = client.post(
                "/api/chat",
                json={
                    "question": "What do I need to do to keep my Medicaid?",
                    "lang": "en",
                },
            )

        body = resp.json()
        assert resp.status_code == 200
        assert body["guardian_passed"] is False
        assert body["guardian_blocked_reason"] == "groundedness"
        # The hallucinated fee must NOT appear in the returned answer
        assert "$500" not in body["answer"]
        assert SAFE_FALLBACK_EN in body["answer"]
        # Citations are still returned so the user can read the source directly
        assert len(body["citations"]) == 1
        assert body["citations"][0]["source_id"] == "cms-ifc-2454"


# ---------------------------------------------------------------------------
# Unit test: watsonx down at the guardian module level (not via main.py)
# ---------------------------------------------------------------------------


class TestGuardianWatsonxDown:
    def test_harm_check_timeout_auto_skips(self) -> None:
        with (
            patch("src.config.settings.LLM_PROVIDER", "auto"),
            patch("src.llm.guardian.get_access_token", return_value="test-token"),
            patch("src.llm.guardian.httpx.Client") as mock_cls,
        ):
            mc = MagicMock()
            mock_cls.return_value.__enter__.return_value = mc
            mc.post.side_effect = httpx.TimeoutException("timed out")
            result = check_harm("any question")

        assert result.passed is True
        assert result.skipped is True

    def test_groundedness_check_5xx_auto_skips(self) -> None:
        with (
            patch("src.config.settings.LLM_PROVIDER", "auto"),
            patch("src.llm.guardian.get_access_token", return_value="test-token"),
            patch("src.llm.guardian.httpx.Client") as mock_cls,
        ):
            mc = MagicMock()
            mock_cls.return_value.__enter__.return_value = mc
            req = httpx.Request("POST", "https://mock")
            mc.post.side_effect = httpx.HTTPStatusError(
                "503", request=req, response=httpx.Response(503, request=req)
            )
            result = check_groundedness(
                "some answer", _SAMPLE_CHUNKS, question="How many hours?"
            )

        assert result.passed is True
        assert result.skipped is True


# ---------------------------------------------------------------------------
# Empty API key behaviour in Guardian checks
# ---------------------------------------------------------------------------


class TestGuardianEmptyApiKey:
    def test_auto_empty_key_harm_skips(self) -> None:
        """With provider=auto and no API key, check_harm must return skipped=True."""
        with (
            patch("src.config.settings.LLM_PROVIDER", "auto"),
            patch("src.config.settings.WATSONX_API_KEY", ""),
        ):
            result = check_harm("How many hours do I need?")

        assert result.passed is True
        assert result.skipped is True

    def test_auto_empty_key_groundedness_skips(self) -> None:
        """auto + empty API key: check_groundedness must return skipped=True."""
        with (
            patch("src.config.settings.LLM_PROVIDER", "auto"),
            patch("src.config.settings.WATSONX_API_KEY", ""),
        ):
            result = check_groundedness(
                "You need 80 hours.", _SAMPLE_CHUNKS, question="How many hours?"
            )

        assert result.passed is True
        assert result.skipped is True

    def test_auto_empty_key_relevance_skips(self) -> None:
        """auto + empty API key: check_relevance must return skipped=True."""
        with (
            patch("src.config.settings.LLM_PROVIDER", "auto"),
            patch("src.config.settings.WATSONX_API_KEY", ""),
        ):
            result = check_relevance(
                "You need 80 hours.", "How many hours?", _SAMPLE_CHUNKS
            )

        assert result.passed is True
        assert result.skipped is True

    def test_watsonx_empty_key_harm_raises(self) -> None:
        """With provider=watsonx and no API key, check_harm must raise ValueError."""
        with (
            patch("src.config.settings.LLM_PROVIDER", "watsonx"),
            patch("src.config.settings.WATSONX_API_KEY", ""),
        ):
            with pytest.raises(ValueError, match="WATSONX_API_KEY"):
                check_harm("How many hours do I need?")
