"""Hardening headers on API responses, the docs and the health probes."""

from __future__ import annotations

from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis

from app.core.config import Settings, get_settings
from app.core.redis import redis_dependency
from app.main import create_app


async def test_api_responses_carry_security_headers(client: AsyncClient) -> None:
    response = await client.get("/api/v1/auth/me")  # 401 without a token, still hardened
    assert response.status_code == 401
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert "strict-transport-security" not in response.headers


async def test_docs_keep_their_scripts_and_production_adds_hsts(
    client: AsyncClient, fake_redis: Redis
) -> None:
    docs = await client.get("/docs")
    assert docs.status_code == 200
    assert "content-security-policy" not in docs.headers
    assert docs.headers["x-frame-options"] == "DENY"

    production = Settings(
        app_env="production",
        secret_key="s" * 64,
        field_encryption_key="f" * 64,
    )
    app = create_app(production)
    app.dependency_overrides[get_settings] = lambda: production
    app.dependency_overrides[redis_dependency] = lambda: fake_redis
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="https://testserver") as live:
        response = await live.get("/health/live")
    assert response.headers["strict-transport-security"].startswith("max-age=31536000")
