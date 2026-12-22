"""Celery application: background jobs and the beat schedule.

Scheduled jobs (added in later phases):
  - release expired unit holds           every minute
  - mark overdue installments/penalties  daily 01:00 Cairo
  - site-visit and installment reminders every 15 minutes
"""

from __future__ import annotations

from celery import Celery
from celery.signals import setup_logging

from app.core.config import get_settings
from app.core.logging import configure_logging

settings = get_settings()

celery_app = Celery(
    "eshbelia",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["app.workers.tasks.system"],
)

celery_app.conf.update(
    timezone=settings.app_timezone,
    enable_utc=True,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_time_limit=300,
    task_soft_time_limit=240,
    result_expires=3600,
    broker_connection_retry_on_startup=True,
    beat_schedule={
        "heartbeat": {
            "task": "system.heartbeat",
            "schedule": 300.0,
        },
    },
)


@setup_logging.connect
def _configure_celery_logging(**_: object) -> None:
    # Route Celery's logs through our structlog configuration.
    configure_logging(settings.log_level, json=settings.log_json)


# `celery -A app.workers.celery_app` looks for `app` or `celery` attributes.
app = celery_app
