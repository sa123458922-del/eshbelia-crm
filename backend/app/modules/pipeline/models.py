"""Pipeline: lost reasons, stage history and site visits (PLAN.md §2.3, Phase 4).

Stage changes are written to ``lead_stage_history`` by the pipeline service only, never by
hand, so funnel reports and "days in stage" can be computed from one append-only table.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import Entity, version_column
from app.db.types import live_unique, pg_enum
from app.modules.leads.models import LeadStage


class LostReason(Entity, Base):
    """Why a lead was closed without a sale. ``is_system`` reasons are set by the system
    (e.g. a cancelled contract) and can't be picked by hand."""

    __tablename__ = "lost_reasons"
    __table_args__ = (
        live_unique("uq_lost_reasons_code", "code", where="code IS NOT NULL"),
        live_unique("uq_lost_reasons_name_ar", "name_ar"),
    )

    code: Mapped[str | None] = mapped_column(String(40))
    name_ar: Mapped[str] = mapped_column(String(120), nullable=False)
    name_en: Mapped[str | None] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    is_system: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    sort_order: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=100, server_default=text("100")
    )
    version: Mapped[int] = version_column()
    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class LeadStageHistory(Base):
    """One row per stage change (and one for the lead's creation). Append-only."""

    __tablename__ = "lead_stage_history"
    __table_args__ = (
        Index("ix_lead_stage_history_lead", "lead_id", "changed_at"),
        Index("ix_lead_stage_history_to", "to_stage", "changed_at"),
        CheckConstraint("from_stage IS NULL OR from_stage <> to_stage", name="changes_stage"),
        CheckConstraint("to_stage <> 'lost' OR lost_reason_id IS NOT NULL", name="lost_has_reason"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id"), nullable=False
    )
    from_stage: Mapped[LeadStage | None] = mapped_column(pg_enum(LeadStage, "lead_stage"))
    to_stage: Mapped[LeadStage] = mapped_column(pg_enum(LeadStage, "lead_stage"), nullable=False)
    changed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    seconds_in_prev_stage: Mapped[int | None] = mapped_column(Integer)
    lost_reason_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("lost_reasons.id")
    )
    note: Mapped[str | None] = mapped_column(String(500))
    # Set by a sales event (visit, reservation, contract) rather than a person's choice.
    is_system: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )


class VisitStatus(StrEnum):
    SCHEDULED = "scheduled"
    COMPLETED = "completed"
    NO_SHOW = "no_show"
    CANCELLED = "cancelled"


class SiteVisit(Entity, Base):
    """A client's visit to a project. Rescheduling moves the same row (the audit log keeps
    the old time); a lead has at most one scheduled visit at a time."""

    __tablename__ = "site_visits"
    __table_args__ = (
        live_unique("uq_site_visits_lead_scheduled", "lead_id", where="status = 'scheduled'"),
        Index(
            "ix_site_visits_agent_time",
            "agent_id",
            "scheduled_at",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_site_visits_due",
            "scheduled_at",
            postgresql_where=text("status = 'scheduled' AND deleted_at IS NULL"),
        ),
        CheckConstraint("duration_min BETWEEN 15 AND 480", name="duration_range"),
        CheckConstraint(
            "(status = 'scheduled') = (closed_at IS NULL)", name="closed_when_not_scheduled"
        ),
        CheckConstraint(
            "status <> 'cancelled' OR cancel_reason IS NOT NULL", name="cancel_has_reason"
        ),
    )

    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id"), nullable=False, index=True
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False, index=True
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_min: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=60, server_default=text("60")
    )
    status: Mapped[VisitStatus] = mapped_column(
        pg_enum(VisitStatus, "visit_status"),
        nullable=False,
        default=VisitStatus.SCHEDULED,
        server_default=VisitStatus.SCHEDULED.value,
    )
    notes: Mapped[str | None] = mapped_column(Text)
    outcome_notes: Mapped[str | None] = mapped_column(Text)
    cancel_reason: Mapped[str | None] = mapped_column(String(300))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reschedule_count: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default=text("0")
    )
    reminder_24h_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reminder_1h_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = version_column()
    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012
