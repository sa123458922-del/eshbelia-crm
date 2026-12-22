"""System tasks: heartbeat proves the worker and beat are alive end to end."""

from __future__ import annotations

from app.core.clock import utcnow
from app.core.logging import get_logger
from app.workers.celery_app import celery_app

log = get_logger(__name__)


@celery_app.task(name="system.heartbeat")
def heartbeat() -> str:
    now = utcnow().isoformat()
    log.info("worker_heartbeat", at=now)
    return now
