"""Broker companies, their agents, commission rules and commissions (PLAN.md §2.6, Phase 7).

A lead brought by a broker carries ``broker_company_id`` and, when known, ``broker_agent_id``
(a composite foreign key keeps the agent inside that company). A broker user logs in as one
agent (``users.broker_agent_id``) and sees only their company's leads.

A commission is created when a broker lead's contract is signed, from the most specific
active rule. The rule's rate, basis and eligibility threshold are copied onto the commission,
so later rule changes never touch it. Payments move it from pending to eligible; Finance then
approves and pays it.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import Entity, version_column
from app.db.types import MONEY, live_unique, pg_enum
from app.modules.inventory.models import UnitType

PCT = Numeric(7, 4)


class BrokerStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"


class CommissionBasis(StrEnum):
    NET_PRICE = "net_price"
    LIST_PRICE = "list_price"


class CommissionStatus(StrEnum):
    PENDING = "pending"
    ELIGIBLE = "eligible"
    APPROVED = "approved"
    PAID = "paid"
    CANCELLED = "cancelled"
    CLAWBACK_DUE = "clawback_due"  # the contract was cancelled after payout
    CLAWED_BACK = "clawed_back"


# Statuses that still follow the contract's collections (pending <-> eligible).
OPEN_COMMISSION = (CommissionStatus.PENDING, CommissionStatus.ELIGIBLE)


class BrokerCompany(Entity, Base):
    __tablename__ = "broker_companies"
    __table_args__ = (
        Index(
            "uq_broker_companies_name_ar",
            text("lower(name_ar)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        live_unique(
            "uq_broker_companies_register_no",
            "commercial_register_no",
            where="commercial_register_no IS NOT NULL",
        ),
        CheckConstraint(
            "agreement_end IS NULL OR agreement_start IS NULL OR agreement_end >= agreement_start",
            name="agreement_range",
        ),
    )

    name_ar: Mapped[str] = mapped_column(String(200), nullable=False)
    name_en: Mapped[str | None] = mapped_column(String(200))
    commercial_register_no: Mapped[str | None] = mapped_column(String(40))
    tax_card_no: Mapped[str | None] = mapped_column(String(40))
    phone_e164: Mapped[str | None] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(254))
    address: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[BrokerStatus] = mapped_column(
        pg_enum(BrokerStatus, "broker_status"),
        nullable=False,
        default=BrokerStatus.ACTIVE,
        server_default=BrokerStatus.ACTIVE.value,
    )
    agreement_start: Mapped[date | None] = mapped_column(Date)
    agreement_end: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = version_column()

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class BrokerAgent(Entity, Base):
    __tablename__ = "broker_agents"
    __table_args__ = (
        # Target of the (broker_agent_id, broker_company_id) foreign keys on leads.
        UniqueConstraint("id", "broker_company_id", name="uq_broker_agents_id_company"),
        live_unique("uq_broker_agents_phone", "phone_e164"),
        Index("ix_broker_agents_company", "broker_company_id"),
    )

    broker_company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("broker_companies.id"), nullable=False
    )
    full_name_ar: Mapped[str] = mapped_column(String(200), nullable=False)
    full_name_en: Mapped[str | None] = mapped_column(String(200))
    phone_e164: Mapped[str] = mapped_column(String(20), nullable=False)
    email: Mapped[str | None] = mapped_column(String(254))
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    version: Mapped[int] = version_column()

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class CommissionRule(Entity, Base):
    """Rate for a project (or every project), a broker company (or every company) and a
    unit type (or every type), valid over a date range. The most specific match wins."""

    __tablename__ = "commission_rules"
    __table_args__ = (
        CheckConstraint("rate_pct > 0 AND rate_pct <= 100", name="rate_range"),
        CheckConstraint(
            "eligible_after_collected_pct >= 0 AND eligible_after_collected_pct <= 100",
            name="eligible_range",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from", name="effective_range"
        ),
        Index("ix_commission_rules_lookup", "project_id", "broker_company_id"),
    )

    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id")
    )
    broker_company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("broker_companies.id")
    )
    unit_type: Mapped[UnitType | None] = mapped_column(pg_enum(UnitType, "unit_type"))
    rate_pct: Mapped[Decimal] = mapped_column(PCT, nullable=False)
    basis: Mapped[CommissionBasis] = mapped_column(
        pg_enum(CommissionBasis, "commission_basis"),
        nullable=False,
        default=CommissionBasis.NET_PRICE,
        server_default=CommissionBasis.NET_PRICE.value,
    )
    eligible_after_collected_pct: Mapped[Decimal] = mapped_column(
        PCT, nullable=False, default=Decimal(0), server_default="0"
    )
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(String(300))
    version: Mapped[int] = version_column()

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class Commission(Entity, Base):
    """One per contract (agreed default 6). ``rate_pct``, ``basis`` and the eligibility
    threshold are snapshots of the rule at signing (or set by hand when no rule matched)."""

    __tablename__ = "commissions"
    __table_args__ = (
        live_unique("uq_commissions_contract", "contract_id"),
        CheckConstraint("rate_pct >= 0 AND rate_pct <= 100", name="rate_range"),
        CheckConstraint("base_amount >= 0 AND amount >= 0", name="amounts_nonnegative"),
        CheckConstraint(
            "eligible_after_collected_pct >= 0 AND eligible_after_collected_pct <= 100",
            name="eligible_range",
        ),
        CheckConstraint(
            "status NOT IN ('approved', 'paid', 'clawback_due', 'clawed_back') "
            "OR approved_at IS NOT NULL",
            name="approved_has_time",
        ),
        CheckConstraint(
            "status NOT IN ('paid', 'clawback_due', 'clawed_back') "
            "OR (paid_at IS NOT NULL AND paid_on IS NOT NULL)",
            name="paid_has_time",
        ),
        CheckConstraint(
            "status <> 'cancelled' OR cancel_reason IS NOT NULL", name="cancel_has_reason"
        ),
        CheckConstraint(
            "status NOT IN ('clawback_due', 'clawed_back') OR clawback_due_at IS NOT NULL",
            name="clawback_has_time",
        ),
        CheckConstraint(
            "status <> 'clawed_back' "
            "OR (clawed_back_on IS NOT NULL AND clawed_back_at IS NOT NULL)",
            name="clawed_back_has_date",
        ),
        Index("ix_commissions_status", "status"),
        Index("ix_commissions_company", "broker_company_id"),
    )

    contract_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contracts.id"), nullable=False
    )
    broker_company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("broker_companies.id"), nullable=False
    )
    broker_agent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("broker_agents.id")
    )
    commission_rule_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("commission_rules.id")
    )
    basis: Mapped[CommissionBasis] = mapped_column(
        pg_enum(CommissionBasis, "commission_basis"), nullable=False
    )
    base_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    rate_pct: Mapped[Decimal] = mapped_column(PCT, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    eligible_after_collected_pct: Mapped[Decimal] = mapped_column(
        PCT, nullable=False, default=Decimal(0), server_default="0"
    )
    status: Mapped[CommissionStatus] = mapped_column(
        pg_enum(CommissionStatus, "commission_status"),
        nullable=False,
        default=CommissionStatus.PENDING,
        server_default=CommissionStatus.PENDING.value,
    )
    eligible_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_on: Mapped[date | None] = mapped_column(Date)
    payment_reference: Mapped[str | None] = mapped_column(String(120))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(String(300))
    # Paid out, then the contract was cancelled: the broker owes it back.
    clawback_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    clawed_back_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    clawed_back_on: Mapped[date | None] = mapped_column(Date)
    clawback_reference: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(String(500))
    version: Mapped[int] = version_column()

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012
