"""Hardening headers on API responses, the docs and the health probes."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def test_api_responses_carry_security_headers() -> None:
    client = TestClient(create_app())
    response = client.get("/api/v1/auth/me")  # 401 without a token, still hardened
    assert response.status_code == 401
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert "strict-transport-security" not in response.headers


def test_docs_keep_their_scripts_and_production_adds_hsts() -> None:
    docs = TestClient(create_app()).get("/docs")
    assert docs.status_code == 200
    assert "content-security-policy" not in docs.headers
    assert docs.headers["x-frame-options"] == "DENY"

    production = Settings(
        app_env="production",
        secret_key="s" * 64,
        field_encryption_key="f" * 64,
    )
    live = TestClient(create_app(production)).get("/health/live")
    assert live.headers["strict-transport-security"].startswith("max-age=31536000")
