"""Celery application: background jobs and the beat schedule.

Scheduled jobs:
  - site-visit reminders                 every 5 minutes (phase 4)
  - release expired holds/reservations   every minute (phase 5)
  - mark overdue installments/penalties  daily 01:00 Cairo (phase 6)
  - notification emails                  every minute (phase 9)
  - hold/reservation/task deadlines      every 5 minutes (phase 9)
  - installment reminders                daily 08:00 Cairo (phase 9)
"""

from __future__ import annotations

from celery import Celery
from celery.schedules import crontab
from celery.signals import setup_logging

from app.core.config import get_settings
from app.core.logging import configure_logging

settings = get_settings()

celery_app = Celery(
    "eshbelia",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=[
        "app.workers.tasks.system",
        "app.workers.tasks.reminders",
        "app.workers.tasks.sales",
        "app.workers.tasks.finance",
        "app.workers.tasks.notifications",
    ],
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
        "visit-reminders": {
            "task": "pipeline.visit_reminders",
            "schedule": 300.0,
            # A run that waited longer than its interval is useless: the next one covers it.
            "options": {"expires": 280},
        },
        "expire-holds-and-reservations": {
            "task": "sales.expire_holds_and_reservations",
            "schedule": 60.0,
            "options": {"expires": 55},
        },
        # Cairo time (``timezone`` above). Idempotent, so a late or repeated run is harmless.
        "overdue-and-penalties": {
            "task": "finance.overdue_and_penalties",
            "schedule": crontab(hour=1, minute=0),
        },
        "notification-emails": {
            "task": "notifications.send_emails",
            "schedule": 60.0,
            "options": {"expires": 55},
        },
        "deadline-reminders": {
            "task": "notifications.deadline_reminders",
            "schedule": 300.0,
            "options": {"expires": 280},
        },
        # After the overdue run, at the start of the working day.
        "installment-reminders": {
            "task": "notifications.installment_reminders",
            "schedule": crontab(hour=8, minute=0),
        },
    },
)


@setup_logging.connect
def _configure_celery_logging(**_: object) -> None:
    # Route Celery's logs through our structlog configuration.
    configure_logging(settings.log_level, json=settings.log_json)


# `celery -A app.workers.celery_app` looks for `app` or `celery` attributes.
app = celery_app
