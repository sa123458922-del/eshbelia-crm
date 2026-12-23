"""The scheduled overdue/penalty job as Celery runs it: its own engine, committed per contract.

The job's logic is covered in test_finance.py through ``run_overdue``; this checks the worker
wrapper (engine, system actor, ``asyncio.run``) and the beat entry.
"""

from __future__ import annotations

import pytest
from celery.schedules import crontab

from app.workers.celery_app import celery_app
from app.workers.tasks.finance import overdue_and_penalties

pytestmark = pytest.mark.integration


def test_overdue_task_runs_against_the_database(migrated_database: str) -> None:
    # Other tests roll back, so there are no signed contracts here: the run is a no-op.
    assert overdue_and_penalties() == 0


def test_overdue_task_is_scheduled_daily_at_one_cairo_time() -> None:
    entry = celery_app.conf.beat_schedule["overdue-and-penalties"]
    assert entry["task"] == "finance.overdue_and_penalties"
    assert entry["schedule"] == crontab(hour=1, minute=0)
    assert str(celery_app.conf.timezone) == "Africa/Cairo"
