"""Application configuration loaded from environment variables via pydantic-settings."""

from __future__ import annotations

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All runtime configuration for StayCovered.

    Set values in a ``.env`` file or as real environment variables.
    See ``.env.example`` for the full list.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ------------------------------------------------------------------ #
    # LLM provider routing                                                 #
    # ------------------------------------------------------------------ #
    LLM_PROVIDER: Literal["watsonx", "ollama", "auto"] = "auto"
    """
    watsonx — always use watsonx.ai; fail hard if unavailable.
    ollama  — always use local Ollama; no watsonx.ai calls.
    auto    — try watsonx.ai first; on connection error / timeout / HTTP 5xx,
              retry with Ollama granite4:micro and set backup_mode=True.
    """

    # ------------------------------------------------------------------ #
    # watsonx.ai credentials                                               #
    # ------------------------------------------------------------------ #
    WATSONX_API_KEY: str = ""
    WATSONX_PROJECT_ID: str = ""
    WATSONX_URL: str = "https://us-south.ml.cloud.ibm.com"

    # ------------------------------------------------------------------ #
    # Ollama                                                               #
    # ------------------------------------------------------------------ #
    OLLAMA_URL: str = "http://localhost:11434"

    # ------------------------------------------------------------------ #
    # Model IDs                                                            #
    # ------------------------------------------------------------------ #
    GRANITE_MODEL: str = "ibm/granite-4-8b-instruct"
    """Granite 4 model ID on watsonx.ai."""

    GRANITE_FALLBACK_MODEL: str = "granite4:micro"
    """Ollama model tag used when watsonx.ai is unavailable."""

    GUARDIAN_MODEL: str = "ibm/granite-guardian-3-8b"
    """Granite Guardian model ID on watsonx.ai."""

    EMBED_MODEL: str = "ibm/granite-embedding-278m-multilingual"
    """Embedding model ID for RAG indexing and querying."""

    # ------------------------------------------------------------------ #
    # RAG / Chroma                                                         #
    # ------------------------------------------------------------------ #
    CHROMA_PATH: str = "data/chroma_db"
    """Path to the pre-built Chroma collection (read-only at runtime)."""

    TOP_K: int = 5
    """Number of RAG chunks to retrieve per query."""

    # ------------------------------------------------------------------ #
    # Timeouts                                                             #
    # ------------------------------------------------------------------ #
    LLM_TIMEOUT_SECONDS: int = 15
    """Seconds to wait for a watsonx.ai response before triggering fallback."""


# Module-level singleton — import this everywhere.
settings = Settings()
