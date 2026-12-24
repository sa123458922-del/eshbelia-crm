"""Cancellation and transfer (تنازل) of signed contracts (PLAN.md §2.4, Phase 8).

Both are requests that a Sales Director approves through ``approval_requests`` (which points
back at them through ``cancellation_id`` / ``transfer_id``). Nothing is rewritten:

- a cancellation snapshots the money received, the deduction and the refund owed; refunds
  are negative payments that point at it (``payments.cancellation_id``)
- a transfer closes the current ``contract_parties`` and opens new ones from its effective
  date, so who owned the unit on any day stays answerable; its fee is a contract charge
  (``contract_charges.transfer_id``)
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.clock import utcnow
from app.db.base import Base
from app.db.mixins import Entity, version_column
from app.db.types import MONEY, live_unique, pg_enum


class CancellationStatus(StrEnum):
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"  # the contract is cancelled; refunds may still be owed
    REFUNDED = "refunded"  # every pound of the refund has gone out
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


# A cancellation that went through: the contract is cancelled.
EFFECTIVE_CANCELLATION = (CancellationStatus.APPROVED, CancellationStatus.REFUNDED)


class TransferStatus(StrEnum):
    PENDING_APPROVAL = "pending_approval"
    COMPLETED = "completed"  # approved and applied in the same transaction
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


class CancellationReason(Entity, Base):
    """Why a contract was cancelled; the list is managed like lost reasons."""

    __tablename__ = "cancellation_reasons"
    __table_args__ = (
        live_unique("uq_cancellation_reasons_code", "code", where="code IS NOT NULL"),
        live_unique("uq_cancellation_reasons_name_ar", "name_ar"),
    )

    code: Mapped[str | None] = mapped_column(String(40))
    name_ar: Mapped[str] = mapped_column(String(120), nullable=False)
    name_en: Mapped[str | None] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    sort_order: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=100, server_default=text("100")
    )
    version: Mapped[int] = version_column()
    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class ContractCancellation(Entity, Base):
    """A request to cancel a signed contract, and once approved, what is refunded.

    ``total_paid`` is the money actually received on the contract (cleared receipts minus
    reversals), re-read when the request is decided. The deduction is a % of it, so
    ``penalty_amount + refund_amount = total_paid`` always holds."""

    __tablename__ = "contract_cancellations"
    __table_args__ = (
        live_unique(
            "uq_contract_cancellations_open",
            "contract_id",
            where="status NOT IN ('rejected', 'withdrawn')",
        ),
        Index("ix_contract_cancellations_status", "status", "requested_at"),
        CheckConstraint("penalty_pct >= 0 AND penalty_pct <= 100", name="penalty_pct_range"),
        CheckConstraint(
            "total_paid >= 0 AND penalty_amount >= 0 AND refund_amount >= 0",
            name="amounts_nonnegative",
        ),
        CheckConstraint("penalty_amount + refund_amount = total_paid", name="refund_adds_up"),
        CheckConstraint(
            "refunded_amount >= 0 AND refunded_amount <= refund_amount", name="refunded_range"
        ),
        CheckConstraint(
            "status IN ('approved', 'refunded') OR refunded_amount = 0",
            name="refunds_after_approval",
        ),
        CheckConstraint(
            "status NOT IN ('approved', 'refunded') "
            "OR (effective_at IS NOT NULL AND (status = 'refunded') = "
            "(refunded_amount = refund_amount))",
            name="refunded_iff_paid_out",
        ),
    )

    contract_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contracts.id"), nullable=False
    )
    reason_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cancellation_reasons.id"), nullable=False
    )
    reason_notes: Mapped[str | None] = mapped_column(String(1000))
    total_paid: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    penalty_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    penalty_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    refund_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    refunded_amount: Mapped[Decimal] = mapped_column(
        MONEY, nullable=False, default=Decimal(0), server_default="0"
    )
    status: Mapped[CancellationStatus] = mapped_column(
        pg_enum(CancellationStatus, "cancellation_status"),
        nullable=False,
        default=CancellationStatus.PENDING_APPROVAL,
        server_default=CancellationStatus.PENDING_APPROVAL.value,
    )
    requested_by_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    # Stamped by the app, not the transaction's now(): two requests in one transaction
    # (tests, scripts) still sort in the order they were made.
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False
    )
    effective_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    refunded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id")
    )
    version: Mapped[int] = version_column()
    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class ContractTransfer(Entity, Base):
    """A transfer (تنازل) of a signed contract to new buyers. ``from_parties`` and
    ``to_parties`` are ``[{contact_id, share_pct, is_primary, name_ar}]`` snapshots."""

    __tablename__ = "contract_transfers"
    __table_args__ = (
        live_unique("uq_contract_transfers_number", "transfer_number"),
        live_unique(
            "uq_contract_transfers_pending",
            "contract_id",
            where="status = 'pending_approval'",
        ),
        Index("ix_contract_transfers_contract", "contract_id"),
        Index("ix_contract_transfers_status", "status", "requested_at"),
        CheckConstraint("transfer_fee >= 0", name="fee_nonnegative"),
        CheckConstraint(
            "(status = 'completed') = (completed_at IS NOT NULL)", name="completed_has_time"
        ),
    )

    transfer_number: Mapped[str] = mapped_column(String(30), nullable=False)
    contract_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contracts.id"), nullable=False
    )
    from_parties: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    to_parties: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    transfer_fee: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    # What the buyers still owed on the schedule when the transfer was asked for / applied.
    remaining_balance: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id")
    )
    status: Mapped[TransferStatus] = mapped_column(
        pg_enum(TransferStatus, "transfer_status"),
        nullable=False,
        default=TransferStatus.PENDING_APPROVAL,
        server_default=TransferStatus.PENDING_APPROVAL.value,
    )
    requested_by_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    # Stamped by the app, not the transaction's now(): two requests in one transaction
    # (tests, scripts) still sort in the order they were made.
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(String(1000))
    version: Mapped[int] = version_column()
    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012
