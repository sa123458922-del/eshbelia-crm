"""Activities: calls, WhatsApp chats, meetings, emails, notes, tasks and web inquiries
(PLAN.md §2.6).

Explicit nullable FKs (contact, lead, unit) instead of a polymorphic pair keep referential
integrity. An activity on a lead always carries the lead's contact too, so the contact's
timeline shows it without a join through leads.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import Entity, version_column
from app.db.types import pg_enum


class ActivityType(StrEnum):
    CALL = "call"
    WHATSAPP = "whatsapp"
    MEETING = "meeting"
    EMAIL = "email"
    NOTE = "note"
    TASK = "task"
    INQUIRY = "inquiry"  # a web-form / API inquiry, written by the capture service


# Activities that count as "we talked to the client" (they move a new lead to contacted
# and refresh the lead's last-contact time).
CONTACT_TYPES = frozenset(
    {ActivityType.CALL, ActivityType.WHATSAPP, ActivityType.MEETING, ActivityType.EMAIL}
)


class Direction(StrEnum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"


class CallOutcome(StrEnum):
    ANSWERED = "answered"
    NO_ANSWER = "no_answer"
    BUSY = "busy"
    SWITCHED_OFF = "switched_off"
    WRONG_NUMBER = "wrong_number"


class Priority(StrEnum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"


class Activity(Entity, Base):
    __tablename__ = "activities"
    __table_args__ = (
        CheckConstraint("num_nonnulls(contact_id, lead_id, unit_id) >= 1", name="has_subject"),
        CheckConstraint(
            "type <> 'task' OR (due_at IS NOT NULL AND assigned_to_id IS NOT NULL)",
            name="task_has_due_and_owner",
        ),
        CheckConstraint(
            "type = 'task' OR (due_at IS NULL AND completed_at IS NULL)", name="only_tasks_due"
        ),
        CheckConstraint("call_outcome IS NULL OR type = 'call'", name="outcome_only_calls"),
        CheckConstraint("duration_sec IS NULL OR duration_sec >= 0", name="duration_positive"),
        Index(
            "ix_activities_lead",
            "lead_id",
            "occurred_at",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_activities_contact",
            "contact_id",
            "occurred_at",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_activities_open_tasks",
            "assigned_to_id",
            "due_at",
            postgresql_where=text("type = 'task' AND completed_at IS NULL AND deleted_at IS NULL"),
        ),
    )

    type: Mapped[ActivityType] = mapped_column(
        pg_enum(ActivityType, "activity_type"), nullable=False
    )
    direction: Mapped[Direction | None] = mapped_column(pg_enum(Direction, "activity_direction"))
    subject: Mapped[str | None] = mapped_column(String(200))
    body: Mapped[str | None] = mapped_column(Text)
    call_outcome: Mapped[CallOutcome | None] = mapped_column(pg_enum(CallOutcome, "call_outcome"))
    duration_sec: Mapped[int | None] = mapped_column(Integer)
    # When it happened (a call logged afterwards can be back-dated); tasks: when created.
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id")
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("leads.id"))
    unit_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("units.id"), index=True
    )
    assigned_to_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When the "due soon" notice went out (phase 9); cleared when due_at moves.
    due_notice_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    priority: Mapped[Priority] = mapped_column(
        pg_enum(Priority, "activity_priority"),
        nullable=False,
        default=Priority.NORMAL,
        server_default=Priority.NORMAL.value,
    )
    # Source details for inquiries (utm, form meta, unknown project code).
    meta: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    version: Mapped[int] = version_column()
    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012
