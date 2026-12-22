"""Time helpers. Store UTC, present in Africa/Cairo.

Services take ``now`` from :func:`utcnow` so tests can freeze time by patching one function.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

CAIRO = ZoneInfo("Africa/Cairo")


def utcnow() -> datetime:
    return datetime.now(UTC)


def to_cairo(value: datetime) -> datetime:
    if value.tzinfo is None:
        msg = "naive datetimes are not allowed; store and pass aware UTC datetimes"
        raise ValueError(msg)
    return value.astimezone(CAIRO)


def cairo_today(now: datetime | None = None) -> date:
    """Business date in Cairo (due dates, overdue checks, daily reports)."""
    return to_cairo(now or utcnow()).date()
