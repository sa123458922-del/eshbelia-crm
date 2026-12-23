"""Finance jobs: overdue installments and late penalties (daily, 01:00 Cairo)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.clock import utcnow
from app.core.config import get_settings
from app.db import audit, soft_delete  # noqa: F401  - register ORM event listeners
from app.db.audit import Actor, set_actor
from app.modules.finance.overdue import run_overdue
from app.workers.celery_app import celery_app
from app.workers.runner import run_async


async def _overdue() -> int:
    engine = create_async_engine(
        get_settings().database_url,
        poolclass=NullPool,
        connect_args={"options": "-c timezone=UTC", "application_name": "eshbelia-worker"},
    )
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            set_actor(session, Actor.system("finance-overdue"))
            result = await run_overdue(session, utcnow())
            return result.contracts
    finally:
        await engine.dispose()


@celery_app.task(name="finance.overdue_and_penalties")
def overdue_and_penalties() -> int:
    return run_async(_overdue())
