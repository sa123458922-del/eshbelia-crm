from __future__ import annotations

import asyncio

from fastapi import FastAPI
from httpx import AsyncClient

from app.core.config import Settings
from app.modules.health.router import get_health_service
from app.modules.health.service import HealthService


async def _ok() -> None:
    return None


async def _boom() -> None:
    raise ConnectionRefusedError


async def _slow() -> None:
    await asyncio.sleep(1)


def _use_probes(app: FastAPI, settings: Settings, **probes: object) -> None:
    app.dependency_overrides[get_health_service] = lambda: HealthService(
        settings,
        probes,  # type: ignore[arg-type]
    )


async def test_health_ok_when_all_dependencies_up(
    app: FastAPI, client: AsyncClient, settings: Settings
) -> None:
    _use_probes(app, settings, database=_ok, redis=_ok)

    resp = await client.get("/health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["environment"] == "test"
    assert set(body["checks"]) == {"database", "redis"}
    assert all(c["status"] == "ok" for c in body["checks"].values())
    assert resp.headers["cache-control"] == "no-store"


async def test_health_503_and_names_the_failing_dependency(
    app: FastAPI, client: AsyncClient, settings: Settings
) -> None:
    _use_probes(app, settings, database=_ok, redis=_boom)

    resp = await client.get("/health")

    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["checks"]["database"]["status"] == "ok"
    assert body["checks"]["redis"] == {
        "status": "fail",
        "latency_ms": body["checks"]["redis"]["latency_ms"],
        "error": "ConnectionRefusedError",
    }


async def test_health_probe_timeout_reported(
    app: FastAPI, client: AsyncClient, settings: Settings
) -> None:
    fast_settings = settings.model_copy(update={"health_check_timeout_seconds": 0.05})
    _use_probes(app, fast_settings, database=_slow)

    resp = await client.get("/health")

    assert resp.status_code == 503
    assert resp.json()["checks"]["database"]["error"] == "timeout"


async def test_liveness_needs_no_dependencies(client: AsyncClient) -> None:
    resp = await client.get("/health/live")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_meta_endpoint(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/meta")
    assert resp.status_code == 200
    body = resp.json()
    assert body["default_locale"] == "ar"
    assert body["currency"] == "EGP"
    assert body["timezone"] == "Africa/Cairo"
