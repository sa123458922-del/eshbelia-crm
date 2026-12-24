"""Notification jobs: send pending emails (every minute), deadline reminders (every five
minutes) and installment reminders (daily). Each run gets its own engine, as in the other
job modules: ``asyncio.run`` starts a fresh event loop and pooled connections can't cross
loops."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.logging import get_logger
from app.db import audit, soft_delete  # noqa: F401  - register ORM event listeners
from app.db.audit import Actor, set_actor
from app.modules.notifications.delivery import get_mailer, send_pending_emails
from app.modules.notifications.reminders import (
    send_deadline_reminders,
    send_installment_reminders,
)
from app.workers.celery_app import celery_app
from app.workers.runner import run_async

log = get_logger(__name__)


async def _run[T](name: str, job: Callable[[AsyncSession, datetime], Awaitable[T]]) -> T:
    engine = create_async_engine(
        get_settings().database_url,
        poolclass=NullPool,
        connect_args={"options": "-c timezone=UTC", "application_name": "eshbelia-worker"},
    )
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            set_actor(session, Actor.system(name))
            return await job(session, utcnow())
    finally:
        await engine.dispose()


@celery_app.task(name="notifications.send_emails")
def send_emails() -> int:
    sent = run_async(
        _run("notification-emails", lambda s, now: send_pending_emails(s, get_mailer(), now))
    )
    if sent:
        log.info("notification_emails_sent", count=sent)
    return sent


@celery_app.task(name="notifications.deadline_reminders")
def deadline_reminders() -> int:
    run = run_async(_run("deadline-reminders", send_deadline_reminders))
    if run.total:
        log.info("deadline_reminders_sent", holds=run.holds, reservations=run.reservations,
                 tasks=run.tasks)  # fmt: skip
    return run.total


@celery_app.task(name="notifications.installment_reminders")
def installment_reminders() -> int:
    run = run_async(_run("installment-reminders", send_installment_reminders))
    if run.total:
        log.info("installment_reminders_sent", count=run.installments)
    return run.total
