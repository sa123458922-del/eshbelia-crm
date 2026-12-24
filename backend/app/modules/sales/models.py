"""Holds, reservations, contracts and approvals (PLAN.md §2.4, Phase 5).

Who occupies a unit is recorded in exactly one place, ``unit_occupancy`` (``unit_id`` is its
primary key), and ``units.status`` follows it through database triggers (change 6). Every
sale operation locks the unit row first (``FOR UPDATE NOWAIT``), and partial unique indexes
on holds, reservations and contracts are a further guard against double booking.

A sale always belongs to a lead: holds, reservations and contracts carry ``lead_id``, so the
lead's data scope decides who sees them, and the stage machine moves the lead along
(reservation → contract → won) as the deal progresses.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import Entity, version_column
from app.db.types import MONEY, live_unique, pg_enum
from app.modules.inventory.models import UnitStatus


class HoldStatus(StrEnum):
    ACTIVE = "active"
    RELEASED = "released"
    EXPIRED = "expired"
    CONVERTED = "converted"


class ReservationStatus(StrEnum):
    ACTIVE = "active"
    CONVERTED = "converted"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class ContractStatus(StrEnum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    SIGNED = "signed"
    CANCELLATION_PENDING = "cancellation_pending"
    CANCELLED = "cancelled"


OPEN_CONTRACT_STATUSES = frozenset({ContractStatus.DRAFT, ContractStatus.PENDING_APPROVAL})


class ApprovalKind(StrEnum):
    CONTRACT_DISCOUNT = "contract_discount"
    CONTRACT_CANCELLATION = "contract_cancellation"
    CONTRACT_TRANSFER = "contract_transfer"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


# Stages a unit can be occupied in (a subset of unit_status, enforced by a CHECK).
OCCUPIED_STAGES = (
    UnitStatus.ON_HOLD,
    UnitStatus.RESERVED,
    UnitStatus.CONTRACTED,
    UnitStatus.SOLD,
    UnitStatus.DELIVERED,
)


class UnitOccupancy(Base):
    """Who holds a unit right now. Insert, update and delete only through the sales
    services; the ``trg_occupancy_sync_unit`` trigger copies ``stage`` onto
    ``units.status`` in the same statement. Not soft-deleted: a released unit has no row."""

    __tablename__ = "unit_occupancy"
    __audited__ = False  # the hold / reservation / contract rows carry the history
    __table_args__ = (
        CheckConstraint(
            "stage IN ('on_hold', 'reserved', 'contracted', 'sold', 'delivered')",
            name="occupied_stage",
        ),
        CheckConstraint("stage <> 'on_hold' OR hold_id IS NOT NULL", name="hold_has_hold"),
        CheckConstraint(
            "stage = 'on_hold' OR reservation_id IS NOT NULL OR contract_id IS NOT NULL",
            name="sale_has_record",
        ),
        Index("ix_unit_occupancy_lead", "lead_id"),
    )

    unit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("units.id"), primary_key=True
    )
    stage: Mapped[UnitStatus] = mapped_column(pg_enum(UnitStatus, "unit_status"), nullable=False)
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id"), nullable=False
    )
    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id"), nullable=False
    )
    hold_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("unit_holds.id")
    )
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("reservations.id")
    )
    contract_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contracts.id", use_alter=True)
    )
    since: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class UnitHold(Entity, Base):
    """A short, free hold on a unit while the client decides (``hold_duration_minutes``)."""

    __tablename__ = "unit_holds"
    __table_args__ = (
        Index(
            "uq_unit_holds_active_unit",
            "unit_id",
            unique=True,
            postgresql_where=text("status = 'active' AND deleted_at IS NULL"),
        ),
        Index(
            "ix_unit_holds_expiring",
            "expires_at",
            postgresql_where=text("status = 'active' AND deleted_at IS NULL"),
        ),
        Index("ix_unit_holds_lead", "lead_id"),
        CheckConstraint("expires_at > created_at", name="expires_after_start"),
        CheckConstraint("(status = 'active') = (closed_at IS NULL)", name="closed_iff_not_active"),
    )

    unit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("units.id"), nullable=False
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id"), nullable=False
    )
    held_by_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[HoldStatus] = mapped_column(
        pg_enum(HoldStatus, "hold_status"),
        nullable=False,
        default=HoldStatus.ACTIVE,
        server_default=HoldStatus.ACTIVE.value,
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    release_reason: Mapped[str | None] = mapped_column(String(300))
    # When the "ending soon" notice went out (phase 9); bookkeeping, not audited.
    expiry_notice_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(String(500))
    version: Mapped[int] = version_column()
    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class Reservation(Entity, Base):
    """A paid reservation (عربون): the unit's price is frozen until the contract is signed
    or ``expires_at`` passes. The deposit itself is recorded as a payment in Phase 6."""

    __tablename__ = "reservations"
    __table_args__ = (
        UniqueConstraint("reservation_number", name="uq_reservations_number"),
        # Target of the contracts' composite FK: a contract's reservation is for its unit.
        UniqueConstraint("id", "unit_id", name="uq_reservations_id_unit"),
        live_unique(
            "uq_reservations_receipt_number", "receipt_number", where="receipt_number IS NOT NULL"
        ),
        Index(
            "uq_reservations_active_unit",
            "unit_id",
            unique=True,
            postgresql_where=text("status = 'active' AND deleted_at IS NULL"),
        ),
        Index(
            "ix_reservations_expiring",
            "expires_at",
            postgresql_where=text("status = 'active' AND deleted_at IS NULL"),
        ),
        Index("ix_reservations_lead", "lead_id"),
        CheckConstraint("deposit_amount > 0", name="deposit_positive"),
        CheckConstraint("unit_price_snapshot > 0", name="price_positive"),
        CheckConstraint("deposit_amount <= unit_price_snapshot", name="deposit_within_price"),
        CheckConstraint("expires_at > reserved_at", name="expires_after_start"),
        CheckConstraint("(status = 'active') = (closed_at IS NULL)", name="closed_iff_not_active"),
        CheckConstraint(
            "status <> 'cancelled' OR cancel_reason IS NOT NULL", name="cancel_has_reason"
        ),
    )

    reservation_number: Mapped[str] = mapped_column(String(30), nullable=False)
    unit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("units.id"), nullable=False
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id"), nullable=False
    )
    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id"), nullable=False
    )
    hold_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("unit_holds.id")
    )
    price_list_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("price_lists.id")
    )
    unit_price_snapshot: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    deposit_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    # The paper receipt handed to the client; the deposit payment row arrives in Phase 6.
    receipt_number: Mapped[str | None] = mapped_column(String(40))
    # The receipt recorded for the deposit (phase 6): a payments row, allocated to the
    # contract's first installments when the contract is signed.
    deposit_payment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payments.id", use_alter=True)
    )
    reserved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[ReservationStatus] = mapped_column(
        pg_enum(ReservationStatus, "reservation_status"),
        nullable=False,
        default=ReservationStatus.ACTIVE,
        server_default=ReservationStatus.ACTIVE.value,
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(String(300))
    notes: Mapped[str | None] = mapped_column(Text)
    # When the "ending soon" notice went out (phase 9); cleared when expires_at moves.
    expiry_notice_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = version_column()
    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class Contract(Entity, Base):
    """The sale contract. ``discount_pct`` and ``net_price`` are generated columns, so they
    can never disagree with the list price and discount they come from."""

    __tablename__ = "contracts"
    __table_args__ = (
        UniqueConstraint("contract_number", name="uq_contracts_number"),
        ForeignKeyConstraint(
            ["reservation_id", "unit_id"],
            ["reservations.id", "reservations.unit_id"],
            name="fk_contracts_reservation_unit",
        ),
        Index(
            "uq_contracts_live_unit",
            "unit_id",
            unique=True,
            postgresql_where=text("status <> 'cancelled' AND deleted_at IS NULL"),
        ),
        Index("ix_contracts_lead", "lead_id"),
        Index("ix_contracts_contact", "contact_id"),
        Index("ix_contracts_status", "status"),
        CheckConstraint("list_price > 0", name="list_price_positive"),
        CheckConstraint(
            "discount_amount >= 0 AND discount_amount < list_price", name="discount_range"
        ),
        CheckConstraint("maintenance_deposit >= 0", name="maintenance_nonnegative"),
        CheckConstraint(
            "status NOT IN ('signed', 'cancellation_pending') OR signed_at IS NOT NULL",
            name="signed_has_time",
        ),
        CheckConstraint(
            "status <> 'cancelled' OR cancel_reason IS NOT NULL", name="cancel_has_reason"
        ),
        # A handed-over unit stays sold to someone: such a contract can't be cancelled.
        CheckConstraint(
            "handed_over_at IS NULL OR (status = 'signed' AND handed_over_by_id IS NOT NULL)",
            name="handover_signed",
        ),
    )

    contract_number: Mapped[str] = mapped_column(String(30), nullable=False)
    unit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("units.id"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id"), nullable=False
    )
    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id"), nullable=False
    )
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    price_list_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("price_lists.id")
    )
    contract_date: Mapped[date] = mapped_column(Date, nullable=False)
    delivery_date: Mapped[date | None] = mapped_column(Date)
    list_price: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(
        MONEY, nullable=False, default=Decimal(0), server_default="0"
    )
    discount_pct: Mapped[Decimal] = mapped_column(
        Numeric(7, 4), Computed("round(discount_amount * 100 / list_price, 4)", persisted=True)
    )
    net_price: Mapped[Decimal] = mapped_column(
        MONEY, Computed("list_price - discount_amount", persisted=True)
    )
    maintenance_deposit: Mapped[Decimal] = mapped_column(
        MONEY, nullable=False, default=Decimal(0), server_default="0"
    )
    status: Mapped[ContractStatus] = mapped_column(
        pg_enum(ContractStatus, "contract_status"),
        nullable=False,
        default=ContractStatus.DRAFT,
        server_default=ContractStatus.DRAFT.value,
    )
    # The decided request (approved or rejected) for the current discount; cleared when the
    # discount changes.
    discount_approval_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("approval_requests.id", use_alter=True)
    )
    signed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    signed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    fully_paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # phase 6
    handed_over_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    handed_over_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    handover_document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", use_alter=True)
    )
    handover_notes: Mapped[str | None] = mapped_column(String(1000))
    signed_document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", use_alter=True)
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(String(300))
    notes: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = version_column()
    __mapper_args__ = {  # noqa: RUF012
        "version_id_col": version,
        "eager_defaults": True,  # read back the generated columns after each flush
    }


class ContractParty(Entity, Base):
    """A buyer on a contract. Joint buyers split ``share_pct`` (total 100). ``valid_to`` is
    set when a transfer ends this party's ownership; null means a current owner.
    ``transfer_id`` is the transfer that made this party an owner."""

    __tablename__ = "contract_parties"
    __table_args__ = (
        live_unique(
            "uq_contract_parties_current",
            "contract_id",
            "contact_id",
            where="valid_to IS NULL",
        ),
        Index("ix_contract_parties_contact", "contact_id"),
        CheckConstraint("share_pct > 0 AND share_pct <= 100", name="share_range"),
        CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name="valid_range"),
    )

    contract_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contracts.id"), nullable=False
    )
    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id"), nullable=False
    )
    share_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    is_primary: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[date | None] = mapped_column(Date)
    transfer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contract_transfers.id")
    )


class ApprovalRequest(Entity, Base):
    """Something that needs a more senior person's yes: a discount over the creator's limit,
    a contract cancellation or a transfer (each points at its own request row)."""

    __tablename__ = "approval_requests"
    __table_args__ = (
        Index(
            "uq_approval_requests_pending",
            "contract_id",
            "kind",
            unique=True,
            postgresql_where=text("status = 'pending' AND deleted_at IS NULL"),
        ),
        Index("ix_approval_requests_status", "status", "requested_at"),
        CheckConstraint("(status = 'pending') = (decided_at IS NULL)", name="decided_iff_closed"),
        CheckConstraint(
            "kind <> 'contract_discount' OR required_discount_pct IS NOT NULL",
            name="discount_has_pct",
        ),
        CheckConstraint(
            "(kind = 'contract_cancellation') = (cancellation_id IS NOT NULL)",
            name="cancellation_has_request",
        ),
        CheckConstraint(
            "(kind = 'contract_transfer') = (transfer_id IS NOT NULL)",
            name="transfer_has_request",
        ),
    )

    kind: Mapped[ApprovalKind] = mapped_column(
        pg_enum(ApprovalKind, "approval_kind"), nullable=False
    )
    contract_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contracts.id"), nullable=False
    )
    cancellation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contract_cancellations.id")
    )
    transfer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contract_transfers.id")
    )
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    required_discount_pct: Mapped[Decimal | None] = mapped_column(Numeric(7, 4))
    status: Mapped[ApprovalStatus] = mapped_column(
        pg_enum(ApprovalStatus, "approval_status"),
        nullable=False,
        default=ApprovalStatus.PENDING,
        server_default=ApprovalStatus.PENDING.value,
    )
    requested_by_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    request_notes: Mapped[str | None] = mapped_column(String(1000))
    decided_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_notes: Mapped[str | None] = mapped_column(String(1000))
    version: Mapped[int] = version_column()
    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class NumberSequence(Base):
    """Human document numbers (``ESH-R-2026-000001``), one counter per kind and year,
    taken under a row lock so two requests never get the same number."""

    __tablename__ = "number_sequences"
    __audited__ = False
    __table_args__ = (PrimaryKeyConstraint("kind", "year", name="pk_number_sequences"),)

    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    last_value: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
