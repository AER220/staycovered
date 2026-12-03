"""tests/test_iam.py -- Tests for IBM Cloud IAM token exchange and caching.

All HTTP calls are mocked via patch("src.llm.iam.httpx.Client").
No live network call is ever made.

Scenarios:
1. First call POSTs to the IAM URL with correct form fields and returns
   the access_token from the response.
2. Second call within the cache window does NOT POST again (returns cached token).
3. A call after the token has expired POSTs again to refresh.
4. Empty WATSONX_API_KEY raises ValueError without making any HTTP call.
5. The Authorization header in client._call_watsonx uses the IAM token,
   not the raw API key.
6. The Authorization header in guardian._call_guardian uses the IAM token,
   not the raw API key.
"""

from __future__ import annotations

import json
import time
from unittest.mock import MagicMock, patch

import httpx
import pytest

from src.llm.iam import IAM_TOKEN_URL, _reset_cache, get_access_token

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _iam_response(access_token: str, expires_in: int = 3600) -> httpx.Response:
    """Build a fake successful IAM token response."""
    body = {
        "access_token": access_token,
        "expires_in": expires_in,
        "token_type": "Bearer",
    }
    req = httpx.Request("POST", IAM_TOKEN_URL)
    return httpx.Response(
        200,
        content=json.dumps(body).encode(),
        headers={"content-type": "application/json"},
        request=req,
    )


def _mock_iam_client(access_token: str, expires_in: int = 3600):
    """Context-manager patcher that returns a fake IAM response."""
    resp = _iam_response(access_token, expires_in)
    mock_cls = MagicMock()
    mock_client = MagicMock()
    mock_cls.return_value.__enter__.return_value = mock_client
    mock_client.post.return_value = resp
    return mock_cls, mock_client


# ---------------------------------------------------------------------------
# 1. First call POSTs to IAM and returns the access_token
# ---------------------------------------------------------------------------


class TestFirstCall:
    def setup_method(self) -> None:
        _reset_cache()

    def test_posts_to_iam_url(self) -> None:
        mock_cls, mock_client = _mock_iam_client("token-abc")
        with (
            patch("src.config.settings.WATSONX_API_KEY", "my-api-key"),
            patch("src.llm.iam.httpx.Client", mock_cls),
        ):
            get_access_token()

        mock_client.post.assert_called_once()
        call_args = mock_client.post.call_args
        assert call_args[0][0] == IAM_TOKEN_URL

    def test_posts_correct_grant_type(self) -> None:
        mock_cls, mock_client = _mock_iam_client("token-abc")
        with (
            patch("src.config.settings.WATSONX_API_KEY", "my-api-key"),
            patch("src.llm.iam.httpx.Client", mock_cls),
        ):
            get_access_token()

        data = mock_client.post.call_args.kwargs["data"]
        assert data["grant_type"] == "urn:ibm:params:oauth:grant-type:apikey"

    def test_posts_api_key_in_body(self) -> None:
        mock_cls, mock_client = _mock_iam_client("token-abc")
        with (
            patch("src.config.settings.WATSONX_API_KEY", "my-api-key"),
            patch("src.llm.iam.httpx.Client", mock_cls),
        ):
            get_access_token()

        data = mock_client.post.call_args.kwargs["data"]
        assert data["apikey"] == "my-api-key"

    def test_returns_access_token_from_response(self) -> None:
        mock_cls, _ = _mock_iam_client("token-xyz-123")
        with (
            patch("src.config.settings.WATSONX_API_KEY", "my-api-key"),
            patch("src.llm.iam.httpx.Client", mock_cls),
        ):
            token = get_access_token()

        assert token == "token-xyz-123"

    def test_content_type_header_is_form_encoded(self) -> None:
        mock_cls, mock_client = _mock_iam_client("token-abc")
        with (
            patch("src.config.settings.WATSONX_API_KEY", "my-api-key"),
            patch("src.llm.iam.httpx.Client", mock_cls),
        ):
            get_access_token()

        headers = mock_client.post.call_args.kwargs["headers"]
        assert headers["Content-Type"] == "application/x-www-form-urlencoded"


# ---------------------------------------------------------------------------
# 2. Second call within cache window does NOT POST again
# ---------------------------------------------------------------------------


class TestCacheHit:
    def setup_method(self) -> None:
        _reset_cache()

    def test_second_call_uses_cache(self) -> None:
        mock_cls, mock_client = _mock_iam_client("cached-token", expires_in=3600)
        with (
            patch("src.config.settings.WATSONX_API_KEY", "my-api-key"),
            patch("src.llm.iam.httpx.Client", mock_cls),
        ):
            token1 = get_access_token()
            token2 = get_access_token()

        # POST must have been called exactly once
        assert mock_client.post.call_count == 1
        assert token1 == "cached-token"
        assert token2 == "cached-token"

    def test_cached_token_value_is_returned(self) -> None:
        mock_cls, _ = _mock_iam_client("my-fresh-token", expires_in=3600)
        with (
            patch("src.config.settings.WATSONX_API_KEY", "my-api-key"),
            patch("src.llm.iam.httpx.Client", mock_cls),
        ):
            get_access_token()
            token = get_access_token()

        assert token == "my-fresh-token"


# ---------------------------------------------------------------------------
# 3. Call after expiry re-fetches
# ---------------------------------------------------------------------------


class TestCacheExpiry:
    def setup_method(self) -> None:
        _reset_cache()

    def test_expired_token_triggers_new_post(self) -> None:
        """When the token is within the refresh buffer (5 min before expiry),
        a new POST is issued."""
        mock_cls, mock_client = _mock_iam_client("old-token", expires_in=1)

        # Freeze time: set the internal expires_at to the past so the cache
        # appears expired on the second call.
        with (
            patch("src.config.settings.WATSONX_API_KEY", "my-api-key"),
            patch("src.llm.iam.httpx.Client", mock_cls),
        ):
            # First call populates the cache with expires_in=1 second
            get_access_token()

        # Now patch _expires_at to be in the past so the token looks expired
        import src.llm.iam as iam_mod

        iam_mod._expires_at = time.monotonic() - 1  # already expired

        mock_cls2, mock_client2 = _mock_iam_client("new-token", expires_in=3600)
        with (
            patch("src.config.settings.WATSONX_API_KEY", "my-api-key"),
            patch("src.llm.iam.httpx.Client", mock_cls2),
        ):
            token = get_access_token()

        mock_client2.post.assert_called_once()
        assert token == "new-token"


# ---------------------------------------------------------------------------
# 4. Empty API key raises ValueError, no HTTP call
# ---------------------------------------------------------------------------


class TestEmptyApiKey:
    def setup_method(self) -> None:
        _reset_cache()

    def test_empty_key_raises_value_error(self) -> None:
        mock_cls = MagicMock()
        with (
            patch("src.config.settings.WATSONX_API_KEY", ""),
            patch("src.llm.iam.httpx.Client", mock_cls),
        ):
            with pytest.raises(ValueError, match="WATSONX_API_KEY"):
                get_access_token()

    def test_empty_key_does_not_post(self) -> None:
        mock_cls = MagicMock()
        with (
            patch("src.config.settings.WATSONX_API_KEY", ""),
            patch("src.llm.iam.httpx.Client", mock_cls),
        ):
            with pytest.raises(ValueError):
                get_access_token()

        mock_cls.assert_not_called()

    def test_fetch_token_directly_with_empty_key_raises(self) -> None:
        """_fetch_token with an empty string will POST but IAM will reject it.
        The ValueError is raised by get_access_token before _fetch_token is called."""
        mock_cls = MagicMock()
        with (
            patch("src.config.settings.WATSONX_API_KEY", ""),
            patch("src.llm.iam.httpx.Client", mock_cls),
        ):
            with pytest.raises(ValueError):
                get_access_token()
        # Confirm httpx.Client itself was never instantiated
        mock_cls.assert_not_called()


# ---------------------------------------------------------------------------
# 5. client._call_watsonx Authorization header uses IAM token, not API key
# ---------------------------------------------------------------------------


class TestClientAuthorizationHeader:
    def setup_method(self) -> None:
        _reset_cache()

    def test_watsonx_client_uses_iam_token_not_api_key(self) -> None:
        """The Authorization header in _call_watsonx must be
        'Bearer <iam_token>', not 'Bearer <api_key>'."""
        from src.llm.client import _call_watsonx

        api_key = "raw-api-key-should-not-appear"
        iam_token = "iam-access-token-xyz"

        wx_body = {"results": [{"generated_text": "80 hours"}]}
        req = httpx.Request("POST", "https://mock")
        wx_resp = httpx.Response(
            200,
            content=json.dumps(wx_body).encode(),
            headers={"content-type": "application/json"},
            request=req,
        )

        mock_cls = MagicMock()
        mock_client = MagicMock()
        mock_cls.return_value.__enter__.return_value = mock_client
        mock_client.post.return_value = wx_resp

        with (
            patch("src.config.settings.WATSONX_API_KEY", api_key),
            patch("src.llm.client.get_access_token", return_value=iam_token),
            patch("src.llm.client.httpx.Client", mock_cls),
        ):
            _call_watsonx("test prompt")

        call_kwargs = mock_client.post.call_args.kwargs
        auth_header = call_kwargs["headers"]["Authorization"]
        assert auth_header == f"Bearer {iam_token}", (
            f"Expected 'Bearer {iam_token}', got {auth_header!r}"
        )
        assert api_key not in auth_header, (
            "Raw API key must not appear in Authorization header"
        )


# ---------------------------------------------------------------------------
# 6. guardian._call_guardian Authorization header uses IAM token, not API key
# ---------------------------------------------------------------------------


class TestGuardianAuthorizationHeader:
    def setup_method(self) -> None:
        _reset_cache()

    def test_guardian_uses_iam_token_not_api_key(self) -> None:
        """The Authorization header in _call_guardian must be
        'Bearer <iam_token>', not 'Bearer <api_key>'."""
        from src.llm.guardian import _call_guardian

        api_key = "raw-api-key-should-not-appear"
        iam_token = "guardian-iam-token-abc"

        guardian_body = {"results": [{"generated_text": "no", "token_logprobs": {}}]}
        req = httpx.Request("POST", "https://mock")
        guardian_resp = httpx.Response(
            200,
            content=json.dumps(guardian_body).encode(),
            headers={"content-type": "application/json"},
            request=req,
        )

        mock_cls = MagicMock()
        mock_client = MagicMock()
        mock_cls.return_value.__enter__.return_value = mock_client
        mock_client.post.return_value = guardian_resp

        with (
            patch("src.config.settings.WATSONX_API_KEY", api_key),
            patch("src.llm.guardian.get_access_token", return_value=iam_token),
            patch("src.llm.guardian.httpx.Client", mock_cls),
        ):
            _call_guardian("test prompt")

        call_kwargs = mock_client.post.call_args.kwargs
        auth_header = call_kwargs["headers"]["Authorization"]
        assert auth_header == f"Bearer {iam_token}", (
            f"Expected 'Bearer {iam_token}', got {auth_header!r}"
        )
        assert api_key not in auth_header, (
            "Raw API key must not appear in Authorization header"
        )
