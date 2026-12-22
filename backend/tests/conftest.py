from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.config import Environment, Settings
from app.main import create_app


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
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Integration tests need real PostgreSQL/Redis. CI sets INTEGRATION=1; locally they are
    skipped unless you opt in (start `make up` first)."""
    if os.environ.get("INTEGRATION") == "1":
        return
    skip = pytest.mark.skip(reason="set INTEGRATION=1 with db/redis running to enable")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)
