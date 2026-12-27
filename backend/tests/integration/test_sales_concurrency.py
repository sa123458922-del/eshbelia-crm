"""Many people booking the same unit at the same moment: exactly one wins (PLAN.md §2.4).

The other integration tests share one connection and roll back; real concurrency needs
separate connections that commit, so this module builds its own throwaway database from the
migrations and drops it afterwards.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator, Iterator
from typing import Any

import psycopg
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings, get_settings
from app.core.permissions import Role
from app.core.redis import redis_dependency
from app.core.security import create_access_token
from app.db.session import get_session
from app.main import create_app
from app.modules.inventory.models import Unit
from app.modules.sales.models import Reservation, UnitHold, UnitOccupancy
from app.modules.users.models import User
from tests.conftest import _TEST_PASSWORD_HASH, BACKEND_DIR

pytestmark = pytest.mark.integration

API = "/api/v1"
PARALLEL = 8


@pytest.fixture(scope="module")
def scratch_url(migrated_database: str) -> Iterator[str]:
    url = make_url(migrated_database)
    name = f"{url.database}_concurrency"
    server = url.set(drivername="postgresql", database="postgres").render_as_string(
        hide_password=False
    )
    with psycopg.connect(server, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{name}"')
        conn.execute(f'CREATE DATABASE "{name}"')
    scratch = url.set(database=name).render_as_string(hide_password=False)
    try:
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=BACKEND_DIR,
            check=True,
            capture_output=True,
            env={**os.environ, "DATABASE_URL": scratch},
        )
        yield scratch
    finally:
        with psycopg.connect(server, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture
async def sessions(scratch_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(
        scratch_url, poolclass=NullPool, connect_args={"options": "-c timezone=UTC"}
    )
    yield async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    await engine.dispose()


@pytest.fixture
async def client(
    settings: Settings, fake_redis: Redis, sessions: async_sessionmaker[AsyncSession]
) -> AsyncIterator[AsyncClient]:
    app: FastAPI = create_app(settings)

    async def _session() -> AsyncIterator[AsyncSession]:
        async with sessions() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[redis_dependency] = lambda: fake_redis
    app.dependency_overrides[get_session] = _session
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as http:
        yield http


async def test_parallel_bookings_have_exactly_one_winner(
    client: AsyncClient, settings: Settings, sessions: async_sessionmaker[AsyncSession]
) -> None:
    async with sessions() as session:
        admin = User(
            email="race-admin@example.com",
            full_name_ar="مدير",
            role=Role.ADMIN,
            password_hash=_TEST_PASSWORD_HASH,
        )
        session.add(admin)
        await session.commit()
    token, _ = create_access_token(user_id=admin.id, role=admin.role.value, settings=settings)
    headers = {"Authorization": f"Bearer {token}"}

    async def ok(method: str, url: str, expect: int = 200, **kw: Any) -> Any:
        resp = await client.request(method, f"{API}{url}", headers=headers, **kw)
        assert resp.status_code == expect, resp.text
        return resp.json()

    project = await ok(
        "POST", "/projects", 201, json={"code": "RACE", "name_ar": "سباق", "city": "السادات"}
    )
    plot = await ok(
        "POST", f"/projects/{project['id']}/plots", 201, json={"code": "P", "area_m2": "500"}
    )
    building = await ok(
        "POST", f"/plots/{plot['id']}/buildings", 201, json={"code": "A", "floors_above": 1}
    )
    await ok(
        "POST",
        f"/buildings/{building['id']}/units/bulk",
        201,
        json={"from_level": 0, "to_level": 0, "units": [
            {"suffix": "01", "area_m2": "100"}, {"suffix": "02", "area_m2": "100"},
        ]},
    )  # fmt: skip
    draft = await ok(
        "POST",
        f"/projects/{project['id']}/price-lists",
        201,
        json={"name": "أساسي", "rules": {"base_price_per_m2": "9000"}},
    )
    await ok("POST", f"/price-lists/{draft['id']}/generate", json={"version": 1})
    await ok("POST", f"/price-lists/{draft['id']}/activate", json={"version": 1})
    units = (await ok("GET", "/units", params={"project_id": project["id"], "sort": "code"}))[
        "items"
    ]
    leads = [
        await ok(
            "POST",
            "/leads",
            201,
            json={
                "source": "walk_in",
                "interest_project_id": project["id"],
                "contact": {
                    "full_name_ar": f"عميل {i}",
                    "phones": [{"phone": f"0101234{i:04d}"}],
                },
            },
        )
        for i in range(PARALLEL)
    ]

    async def attempt(url: str, body: dict[str, Any]) -> tuple[int, str | None]:
        resp = await client.post(f"{API}{url}", headers=headers, json=body)
        return resp.status_code, resp.json().get("code")

    reservations = await asyncio.gather(
        *(
            attempt(
                "/reservations",
                {"unit_id": units[0]["id"], "lead_id": lead["id"], "deposit_amount": "10000"},
            )
            for lead in leads
        )
    )
    holds = await asyncio.gather(
        *(attempt("/holds", {"unit_id": units[1]["id"], "lead_id": lead["id"]}) for lead in leads)
    )

    for results in (reservations, holds):
        assert [status for status, _ in results].count(201) == 1, results
        losers = {code for status, code in results if status != 201}
        assert losers <= {"UNIT_LOCKED", "UNIT_NOT_AVAILABLE", "LEAD_HAS_SALE"}, results
    # The lead that won the reservation is refused the hold for what it is, before it ever
    # touches the unit, so it can't make the valid hold requests lose.
    buyer = next(
        lead for lead, (status, _) in zip(leads, reservations, strict=True) if status == 201
    )
    assert holds[leads.index(buyer)] == (409, "LEAD_HAS_SALE"), holds

    # Same, deterministically: with the unit locked elsewhere, a doomed request still answers
    # LEAD_HAS_SALE rather than UNIT_LOCKED.
    async with sessions() as blocker:
        await blocker.execute(select(Unit.id).where(Unit.id == units[1]["id"]).with_for_update())
        assert await attempt("/holds", {"unit_id": units[1]["id"], "lead_id": buyer["id"]}) == (
            409,
            "LEAD_HAS_SALE",
        )
        await blocker.rollback()

    async with sessions() as session:
        statuses = dict(
            (await session.execute(select(Unit.code, Unit.status).order_by(Unit.code))).all()
        )
        assert [s.value for s in statuses.values()] == ["reserved", "on_hold"]
        assert await session.scalar(select(func.count()).select_from(UnitOccupancy)) == 2
        assert await session.scalar(select(func.count()).select_from(Reservation)) == 1
        assert await session.scalar(select(func.count()).select_from(UnitHold)) == 1
