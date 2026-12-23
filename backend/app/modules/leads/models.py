"""Leads: one inquiry by a contact (PLAN.md §2.3).

A contact can have many leads over time; while a lead for a project is open, a new inquiry
about the same project is a *re-inquiry* on it, not a new lead.

Stage changes go through the pipeline service (``app.modules.pipeline``), which writes
``lead_stage_history``; Phase 5 links the unit being negotiated. ``stage`` already has
every value so the enum never needs altering.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import Entity, version_column
from app.db.types import MONEY, live_unique, pg_enum
from app.modules.contacts.models import Contact
from app.modules.inventory.models import UnitType


class LeadSource(StrEnum):
    WEBSITE = "website"
    WHATSAPP = "whatsapp"
    FACEBOOK_ADS = "facebook_ads"
    INSTAGRAM_ADS = "instagram_ads"
    WALK_IN = "walk_in"
    PHONE_CALL = "phone_call"
    BROKER = "broker"
    REFERRAL = "referral"
    EVENT = "event"


class LeadStage(StrEnum):
    NEW = "new"
    CONTACTED = "contacted"
    QUALIFIED = "qualified"
    SITE_VISIT = "site_visit"
    NEGOTIATION = "negotiation"
    RESERVATION = "reservation"
    CONTRACT = "contract"
    WON = "won"
    LOST = "lost"


# A lead is "open" until it is won or lost.
CLOSED_STAGES = frozenset({LeadStage.WON, LeadStage.LOST})


class PaymentMethod(StrEnum):
    CASH = "cash"
    INSTALLMENTS = "installments"
    EITHER = "either"


class Temperature(StrEnum):
    HOT = "hot"
    WARM = "warm"
    COLD = "cold"


unit_type_enum = pg_enum(UnitType, "unit_type")


class Lead(Entity, Base):
    __tablename__ = "leads"
    __table_args__ = (
        # Capture is idempotent: the same (source, external_ref) is one lead.
        live_unique(
            "uq_leads_source_external_ref",
            "source",
            "external_ref",
            where="external_ref IS NOT NULL",
        ),
        CheckConstraint(
            "budget_min IS NULL OR budget_max IS NULL OR budget_min <= budget_max",
            name="budget_range",
        ),
        CheckConstraint("budget_min IS NULL OR budget_min >= 0", name="budget_min_nonnegative"),
        CheckConstraint("score BETWEEN 0 AND 100", name="score_range"),
        CheckConstraint("inquiry_count >= 1", name="inquiry_count_positive"),
        CheckConstraint(
            "assigned_to_id IS NULL OR assigned_at IS NOT NULL", name="assigned_has_time"
        ),
        CheckConstraint("stage <> 'lost' OR lost_reason_id IS NOT NULL", name="lost_has_reason"),
        # Broker attribution (Phase 7): the agent must belong to the company, a company
        # implies the broker source, and the registration time drives lead protection.
        ForeignKeyConstraint(
            ["broker_agent_id", "broker_company_id"],
            ["broker_agents.id", "broker_agents.broker_company_id"],
            name="fk_leads_broker_agent_company",
        ),
        CheckConstraint(
            "broker_agent_id IS NULL OR broker_company_id IS NOT NULL", name="broker_agent_company"
        ),
        CheckConstraint("broker_company_id IS NULL OR source = 'broker'", name="broker_source"),
        CheckConstraint(
            "(broker_company_id IS NULL) = (broker_registered_at IS NULL)",
            name="broker_registered_time",
        ),
        Index("ix_leads_broker_company", "broker_company_id"),
        Index("ix_leads_stage", "stage", postgresql_where=text("deleted_at IS NULL")),
        Index("ix_leads_created_at", "created_at"),
    )

    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id"), nullable=False, index=True
    )
    source: Mapped[LeadSource] = mapped_column(pg_enum(LeadSource, "lead_source"), nullable=False)
    # utm_*, campaign, ad id, event name, the website form's message…
    source_meta: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    external_ref: Mapped[str | None] = mapped_column(String(120))
    api_client_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("api_clients.id")
    )
    broker_company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("broker_companies.id")
    )
    broker_agent_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # When the broker registered the client: protection runs ``broker_protection_days`` on.
    broker_registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    referred_by_contact_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id"), index=True
    )
    team_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("teams.id"), index=True
    )
    assigned_to_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), index=True
    )
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stage: Mapped[LeadStage] = mapped_column(
        pg_enum(LeadStage, "lead_stage"),
        nullable=False,
        default=LeadStage.NEW,
        server_default=LeadStage.NEW.value,
    )
    stage_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    interest_project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), index=True
    )
    interest_unit_types: Mapped[list[UnitType]] = mapped_column(
        ARRAY(unit_type_enum), nullable=False, default=list, server_default=text("'{}'")
    )
    bedrooms_min: Mapped[int | None] = mapped_column(SmallInteger)
    budget_min: Mapped[Decimal | None] = mapped_column(MONEY)
    budget_max: Mapped[Decimal | None] = mapped_column(MONEY)
    payment_method: Mapped[PaymentMethod | None] = mapped_column(
        pg_enum(PaymentMethod, "payment_method")
    )
    score: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default=text("0")
    )
    score_breakdown: Mapped[dict[str, int]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    temperature: Mapped[Temperature] = mapped_column(
        pg_enum(Temperature, "lead_temperature"),
        nullable=False,
        default=Temperature.COLD,
        server_default=Temperature.COLD.value,
    )
    expected_close_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    lost_reason_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("lost_reasons.id")
    )
    lost_notes: Mapped[str | None] = mapped_column(String(500))
    # The unit being reserved or bought, set by the sales services (Phase 5).
    unit_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("units.id"), index=True
    )
    won_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Last call / WhatsApp / meeting / email logged with the client (stale-lead signal).
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    inquiry_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    last_inquiry_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    version: Mapped[int] = version_column()

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012

    contact: Mapped[Contact] = relationship(foreign_keys=[contact_id], lazy="raise")

    @property
    def is_open(self) -> bool:
        return self.stage not in CLOSED_STAGES


class TeamAssignmentCursor(Base):
    """Round-robin state per team: who got the last lead. Locked with FOR UPDATE."""

    __tablename__ = "team_assignment_cursors"

    team_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("teams.id"), primary_key=True
    )
    last_assigned_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
