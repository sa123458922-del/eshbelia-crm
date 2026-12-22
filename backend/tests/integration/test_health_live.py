"""Runs against real PostgreSQL and Redis (CI services, or `make up` locally with INTEGRATION=1)."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.db.session import dispose_engine, get_engine

pytestmark = pytest.mark.integration


async def test_health_reports_real_dependencies(client: AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200, resp.text
    assert resp.json()["checks"]["database"]["status"] == "ok"
    assert resp.json()["checks"]["redis"]["status"] == "ok"


async def test_migrations_enabled_required_extensions() -> None:
    async with get_engine().connect() as conn:
        rows = await conn.execute(text("SELECT extname FROM pg_extension"))
        installed = {r[0] for r in rows}
    await dispose_engine()
    assert {"pgcrypto", "citext", "pg_trgm", "btree_gist"} <= installed


async def test_sessions_use_utc() -> None:
    async with get_engine().connect() as conn:
        tz = (await conn.execute(text("SHOW timezone"))).scalar_one()
    await dispose_engine()
    assert tz == "UTC"
