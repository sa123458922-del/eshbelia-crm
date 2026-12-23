"""Sales jobs: end holds and reservations whose time is up (every minute)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.clock import utcnow
from app.core.config import get_settings
from app.db import audit, soft_delete  # noqa: F401  - register ORM event listeners
from app.db.audit import Actor, set_actor
from app.modules.sales.expiry import expire_due
from app.workers.celery_app import celery_app
from app.workers.runner import run_async


async def _expire() -> int:
    engine = create_async_engine(
        get_settings().database_url,
        poolclass=NullPool,
        connect_args={"options": "-c timezone=UTC", "application_name": "eshbelia-worker"},
    )
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            set_actor(session, Actor.system("sales-expiry"))
            result = await expire_due(session, utcnow())
            return result.holds + result.reservations
    finally:
        await engine.dispose()


@celery_app.task(name="sales.expire_holds_and_reservations")
def expire_holds_and_reservations() -> int:
    return run_async(_expire())
