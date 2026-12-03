"""src/llm/iam.py -- IBM Cloud IAM token exchange and in-process cache.

Exchanges a WATSONX_API_KEY for a short-lived IAM access token.
The token is cached in memory and refreshed automatically 5 minutes
before it expires.

No token or API key is ever logged.

Usage:
    from src.llm.iam import get_access_token
    token = get_access_token()   # returns cached token or fetches a new one
"""

from __future__ import annotations

import threading
import time

import httpx

from src.config import settings

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

IAM_TOKEN_URL = "https://iam.cloud.ibm.com/identity/token"
_REFRESH_BUFFER_SECONDS = 300  # refresh 5 minutes before expiry

# ---------------------------------------------------------------------------
# In-process cache (module-level, protected by a lock for thread safety)
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_cached_token: str = ""
_expires_at: float = 0.0  # epoch seconds when the token expires


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def get_access_token() -> str:
    """Return a valid IAM access token for watsonx.ai.

    Uses the cached token when it is still fresh.  Fetches a new token
    otherwise.  Thread-safe.

    Raises:
        ValueError: if WATSONX_API_KEY is not configured.
        httpx.HTTPStatusError: if IAM returns a non-2xx response.
        httpx.TimeoutException / httpx.ConnectError: on network failure.
    """
    global _cached_token, _expires_at  # noqa: PLW0603

    api_key = settings.WATSONX_API_KEY
    if not api_key:
        raise ValueError(
            "WATSONX_API_KEY is not set. "
            "Add it to your .env file before calling watsonx.ai."
        )

    with _lock:
        now = time.monotonic()
        if _cached_token and now < _expires_at - _REFRESH_BUFFER_SECONDS:
            return _cached_token

        token, expires_in = _fetch_token(api_key)
        _cached_token = token
        _expires_at = now + expires_in
        return _cached_token


def _fetch_token(api_key: str) -> tuple[str, int]:
    """POST to IAM and return (access_token, expires_in_seconds).

    *api_key* is used only inside this function and is never logged.
    """
    data = {
        "grant_type": "urn:ibm:params:oauth:grant-type:apikey",
        "apikey": api_key,
    }
    headers = {"Content-Type": "application/x-www-form-urlencoded"}

    with httpx.Client(timeout=15) as client:
        response = client.post(IAM_TOKEN_URL, data=data, headers=headers)
        response.raise_for_status()

    body = response.json()
    return body["access_token"], int(body["expires_in"])


# ---------------------------------------------------------------------------
# Test helper -- lets tests reset the cache between cases
# ---------------------------------------------------------------------------


def _reset_cache() -> None:
    """Reset the in-process token cache.  For use in tests only."""
    global _cached_token, _expires_at  # noqa: PLW0603
    with _lock:
        _cached_token = ""
        _expires_at = 0.0
