"""Reminder jobs. Each run gets its own engine: ``asyncio.run`` starts a fresh event loop,
and pooled async connections can't cross loops."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.notify import get_notifier
from app.db import audit, soft_delete  # noqa: F401  - register ORM event listeners
from app.db.audit import Actor, set_actor
from app.modules.pipeline.reminders import send_visit_reminders
from app.workers.celery_app import celery_app
from app.workers.runner import run_async

log = get_logger(__name__)


async def _visit_reminders() -> int:
    engine = create_async_engine(
        get_settings().database_url,
        poolclass=NullPool,
        connect_args={"options": "-c timezone=UTC", "application_name": "eshbelia-worker"},
    )
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            set_actor(session, Actor.system("reminders"))
            return await send_visit_reminders(session, get_notifier(), utcnow())
    finally:
        await engine.dispose()


@celery_app.task(name="pipeline.visit_reminders")
def visit_reminders() -> int:
    sent = run_async(_visit_reminders())
    if sent:
        log.info("visit_reminders_sent", count=sent)
    return sent
