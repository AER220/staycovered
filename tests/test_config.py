"""tests/test_config.py — Day 1 scaffold test.

Verifies that Settings loads with correct defaults and that LLM_PROVIDER
can be overridden via environment variable.
"""

import pytest

from src.config import Settings


def test_default_llm_provider() -> None:
    """LLM_PROVIDER defaults to 'auto' when not set in the environment."""
    s = Settings()
    assert s.LLM_PROVIDER == "auto"


def test_override_llm_provider_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """LLM_PROVIDER is read from the environment."""
    monkeypatch.setenv("LLM_PROVIDER", "watsonx")
    s = Settings()
    assert s.LLM_PROVIDER == "watsonx"


def test_default_top_k() -> None:
    """TOP_K defaults to 5."""
    s = Settings()
    assert s.TOP_K == 5


def test_default_timeout() -> None:
    """LLM_TIMEOUT_SECONDS defaults to 15."""
    s = Settings()
    assert s.LLM_TIMEOUT_SECONDS == 15


def test_default_chroma_path() -> None:
    """CHROMA_PATH defaults to 'data/chroma_db'."""
    s = Settings()
    assert s.CHROMA_PATH == "data/chroma_db"


def test_ollama_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """LLM_PROVIDER can be set to 'ollama'."""
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    s = Settings()
    assert s.LLM_PROVIDER == "ollama"
