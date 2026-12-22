"""Who to tell about what: the seam between business events and delivery.

Phase 4 only logs each notice (visit reminders, re-inquiries). Phase 9 swaps in a notifier
that stores in-app notifications and sends email/WhatsApp, without touching the callers.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.core.logging import get_logger

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Notice:
    kind: str  # e.g. "visit.reminder", "lead.reinquiry"
    user_id: uuid.UUID | None  # who should hear about it; None: nobody owns it yet
    data: dict[str, Any] = field(default_factory=dict)


class Notifier(Protocol):
    async def send(self, notice: Notice) -> None: ...


class LogNotifier:
    async def send(self, notice: Notice) -> None:
        log.info(
            "notice",
            kind=notice.kind,
            user_id=str(notice.user_id) if notice.user_id else None,
            **notice.data,
        )


class MemoryNotifier:
    """Keeps notices in a list; for tests."""

    def __init__(self) -> None:
        self.sent: list[Notice] = []

    async def send(self, notice: Notice) -> None:
        self.sent.append(notice)


_notifier: Notifier = LogNotifier()


def get_notifier() -> Notifier:
    return _notifier


def set_notifier(notifier: Notifier) -> Notifier:
    """Replace the notifier; returns the previous one (tests restore it)."""
    global _notifier
    previous, _notifier = _notifier, notifier
    return previous
