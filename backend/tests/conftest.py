from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any

import fakeredis
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Environment, Settings, get_settings
from app.core.permissions import Role
from app.core.redis import redis_dependency
from app.core.security import create_access_token, hash_password
from app.db.session import get_session
from app.main import create_app
from app.modules.brokers.models import BrokerAgent, BrokerCompany
from app.modules.users.models import User

BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_PASSWORD = "Test-Passw0rd-123"

# argon2 is deliberately slow; hash the shared test password once.
_TEST_PASSWORD_HASH = hash_password(TEST_PASSWORD)


def pytest_asyncio_loop_factories(
    config: pytest.Config, item: pytest.Item
) -> Mapping[str, Callable[[], asyncio.AbstractEventLoop]]:
    # psycopg's async mode can't use Windows' default proactor loop.
    factory = asyncio.SelectorEventLoop if sys.platform == "win32" else asyncio.new_event_loop
    return {"default": factory}


def _test_settings() -> Settings:
    return Settings(
        app_env=Environment.TEST,
        log_json=True,
        log_level="WARNING",
        secret_key="test-secret-key-that-is-long-enough-for-tests-0123456789",
    )


@pytest.fixture
def settings() -> Settings:
    return _test_settings()


@pytest.fixture
async def fake_redis() -> AsyncIterator[Redis]:
    client = fakeredis.FakeAsyncRedis(decode_responses=True)
    yield client
    await client.flushall()
    await client.aclose()


@pytest.fixture
def app(settings: Settings, fake_redis: Redis) -> FastAPI:
    application = create_app(settings)
    application.dependency_overrides[get_settings] = lambda: settings
    application.dependency_overrides[redis_dependency] = lambda: fake_redis
    return application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac


# ---------------- integration: real PostgreSQL ----------------


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Integration tests need a real PostgreSQL (and Redis for the health check). CI sets
    INTEGRATION=1; locally they are skipped unless you opt in (start `make up` first)."""
    if os.environ.get("INTEGRATION") == "1":
        return
    skip = pytest.mark.skip(reason="set INTEGRATION=1 with a database running to enable")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def migrated_database() -> str:
    """Rebuild the schema from migrations once per run (also proves down/up works)."""
    url = get_settings().database_url
    for args in (["downgrade", "base"], ["upgrade", "head"]):
        subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=BACKEND_DIR,
            check=True,
            capture_output=True,
        )
    return url


@pytest.fixture(scope="session")
async def engine(migrated_database: str) -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(
        migrated_database, poolclass=NullPool, connect_args={"options": "-c timezone=UTC"}
    )
    yield eng
    await eng.dispose()


@pytest.fixture
async def db_session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """A session whose commits are savepoints inside one outer transaction that is rolled
    back after the test, so every test starts from the migrated, empty schema."""
    async with engine.connect() as conn:
        outer = await conn.begin()
        session = AsyncSession(
            bind=conn,
            expire_on_commit=False,
            autoflush=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await outer.rollback()


@pytest.fixture
def api(app: FastAPI, db_session: AsyncSession) -> FastAPI:
    async def _session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = _session
    return app


@pytest.fixture
async def http(api: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=api, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac


UserFactory = Callable[..., Awaitable[User]]


@pytest.fixture
def make_user(db_session: AsyncSession) -> UserFactory:
    counter = iter(range(1, 10_000))

    async def _make(role: Role = Role.SALES_AGENT, **fields: Any) -> User:
        n = next(counter)
        if role is Role.BROKER and "broker_agent_id" not in fields:
            # A broker user always logs in as an agent of a broker company.
            company = BrokerCompany(name_ar=f"شركة وساطة {n}")
            db_session.add(company)
            await db_session.flush()
            agent = BrokerAgent(
                broker_company_id=company.id, full_name_ar=f"وسيط {n}", phone_e164=f"+2012{n:08d}"
            )
            db_session.add(agent)
            await db_session.flush()
            fields["broker_agent_id"] = agent.id
        user = User(
            email=fields.pop("email", f"user{n}@example.com"),
            full_name_ar=fields.pop("full_name_ar", f"مستخدم {n}"),
            role=role,
            password_hash=fields.pop("password_hash", _TEST_PASSWORD_HASH),
            **fields,
        )
        db_session.add(user)
        await db_session.commit()
        return user

    return _make


@pytest.fixture
def auth_for(settings: Settings) -> Callable[[User], dict[str, str]]:
    def _headers(user: User) -> dict[str, str]:
        token, _ = create_access_token(user_id=user.id, role=user.role.value, settings=settings)
        return {"Authorization": f"Bearer {token}"}

    return _headers


@pytest.fixture
async def admin(make_user: UserFactory) -> User:
    return await make_user(Role.ADMIN, email="admin@example.com", full_name_ar="مدير النظام")


@pytest.fixture
def admin_headers(admin: User, auth_for: Callable[[User], dict[str, str]]) -> dict[str, str]:
    return auth_for(admin)
