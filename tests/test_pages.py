"""tests/test_pages.py -- Tests for static-page serving and /health endpoint.

Uses FastAPI TestClient.  The Chroma collection is mocked out the same way
test_guardian.py does it (patch src.main.retrieve) so the embedding model
is never loaded.

Scenarios:
1. GET / returns 200, content-type text/html, body contains "StayCovered"
   and the script tag referencing /static/app.js.
2. GET /health returns 200 JSON with keys "status" and "provider".
3. GET /static/index.html returns 200.
4. GET /static/i18n.js returns 200, body contains the escaped JS string
   \\"I'm not sure\\" and does NOT contain &mdash;.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------


@pytest.fixture()
def client():
    """TestClient with retrieve() mocked so Chroma/embeddings are never loaded."""
    from src.main import app

    with patch("src.main.retrieve", return_value=[]):
        yield TestClient(app, raise_server_exceptions=True)


# ---------------------------------------------------------------------------
# GET /
# ---------------------------------------------------------------------------


class TestRootPage:
    def test_root_returns_200(self, client: TestClient) -> None:
        resp = client.get("/")
        assert resp.status_code == 200

    def test_root_content_type_is_html(self, client: TestClient) -> None:
        resp = client.get("/")
        assert resp.headers["content-type"].startswith("text/html"), (
            f"Expected text/html, got {resp.headers['content-type']!r}"
        )

    def test_root_body_contains_staycovered(self, client: TestClient) -> None:
        resp = client.get("/")
        assert "StayCovered" in resp.text

    def test_root_body_contains_app_js_script_tag(self, client: TestClient) -> None:
        resp = client.get("/")
        assert "/static/app.js" in resp.text


# ---------------------------------------------------------------------------
# GET /health
# ---------------------------------------------------------------------------


class TestHealthEndpoint:
    def test_health_returns_200(self, client: TestClient) -> None:
        resp = client.get("/health")
        assert resp.status_code == 200

    def test_health_returns_json(self, client: TestClient) -> None:
        resp = client.get("/health")
        data = resp.json()
        assert isinstance(data, dict)

    def test_health_has_status_key(self, client: TestClient) -> None:
        resp = client.get("/health")
        assert "status" in resp.json()

    def test_health_has_provider_key(self, client: TestClient) -> None:
        resp = client.get("/health")
        assert "provider" in resp.json()

    def test_health_status_is_ok(self, client: TestClient) -> None:
        resp = client.get("/health")
        assert resp.json()["status"] == "ok"


# ---------------------------------------------------------------------------
# GET /static/index.html
# ---------------------------------------------------------------------------


class TestStaticIndexHtml:
    def test_static_index_html_returns_200(self, client: TestClient) -> None:
        resp = client.get("/static/index.html")
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# GET /static/i18n.js
# ---------------------------------------------------------------------------


class TestStaticI18nJs:
    def test_i18n_js_returns_200(self, client: TestClient) -> None:
        resp = client.get("/static/i18n.js")
        assert resp.status_code == 200

    def test_i18n_js_contains_escaped_not_sure(self, client: TestClient) -> None:
        """i18n.js must contain the backslash-escaped JS string \\"I'm not sure\\"."""
        resp = client.get("/static/i18n.js")
        # The raw file bytes must contain the escape sequence: \"I'm not sure\"
        assert r"\"I'm not sure\"" in resp.text, (
            "i18n.js must contain the escaped JS string "
            r"\"I\'m not sure\" (backslash-quoted inside a JS double-quoted string)"
        )

    def test_i18n_js_has_no_mdash_entity(self, client: TestClient) -> None:
        """i18n.js must not contain the HTML entity &mdash; in any string."""
        resp = client.get("/static/i18n.js")
        assert "&mdash;" not in resp.text, (
            "i18n.js must not contain &mdash; in any user-facing string"
        )
