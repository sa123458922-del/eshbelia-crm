"""Shared plumbing for command-line scripts."""

from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db import models  # noqa: F401  - configure every mapper
from app.db.audit import Actor, set_actor
from app.db.session import dispose_engine, get_sessionmaker


def run(main: Coroutine[Any, Any, int | None]) -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json=settings.log_json)
    # psycopg's async mode can't use the Windows proactor loop (Docker is Linux).
    factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    code = asyncio.run(main, loop_factory=factory)
    sys.exit(code or 0)


@asynccontextmanager
async def script_session(name: str) -> AsyncIterator[AsyncSession]:
    """A session whose audit rows are attributed to the named system script."""
    try:
        async with get_sessionmaker()() as session:
            set_actor(session, Actor.system(name))
            yield session
    finally:
        await dispose_engine()
