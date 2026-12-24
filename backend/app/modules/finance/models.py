"""Payment plans, installments, charges and the payments ledger (PLAN.md §2.5, Phase 6).

Money is a signed ledger: a receipt is positive, a refund negative, and a reversal carries the
opposite sign of the payment it reverses. Nothing is edited or deleted once recorded; a mistake
is reversed. What a payment paid for is in ``payment_allocations`` (one row per installment or
charge it touched, negative rows when it was reversed or a cheque bounced), and an
installment's ``paid_amount`` is always the sum of its allocations.

A late-payment penalty is one ``contract_charges`` row per installment, recomputed (never
added to) from the installment's payment history by :mod:`app.modules.finance.penalties`.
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
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import Entity, UUIDPrimaryKey, version_column
from app.db.types import MONEY, live_unique, pg_enum

PCT = Numeric(7, 4)


class PlanType(StrEnum):
    CASH = "cash"
    INSTALLMENTS = "installments"
    CUSTOM = "custom"


class Frequency(StrEnum):
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    SEMI_ANNUAL = "semi_annual"
    ANNUAL = "annual"

    @property
    def months(self) -> int:
        return {"monthly": 1, "quarterly": 3, "semi_annual": 6, "annual": 12}[self.value]


class InstallmentKind(StrEnum):
    DOWN_PAYMENT = "down_payment"
    INSTALLMENT = "installment"
    DELIVERY = "delivery"
    MAINTENANCE = "maintenance"
    OTHER = "other"


class InstallmentStatus(StrEnum):
    PENDING = "pending"
    PARTIALLY_PAID = "partially_paid"
    PAID = "paid"
    OVERDUE = "overdue"
    WAIVED = "waived"
    CANCELLED = "cancelled"


class ChargeKind(StrEnum):
    LATE_PENALTY = "late_penalty"
    TRANSFER_FEE = "transfer_fee"
    ADMIN_FEE = "admin_fee"
    OTHER = "other"


class ChargeStatus(StrEnum):
    OPEN = "open"
    PAID = "paid"
    WAIVED = "waived"
    CANCELLED = "cancelled"


class PaymentKind(StrEnum):
    RECEIPT = "receipt"
    REFUND = "refund"
    REVERSAL = "reversal"


class PaymentMethod(StrEnum):
    CASH = "cash"
    BANK_TRANSFER = "bank_transfer"
    CHEQUE = "cheque"
    CARD = "card"
    INSTAPAY = "instapay"


class ChequeStatus(StrEnum):
    PENDING = "pending"
    CLEARED = "cleared"
    BOUNCED = "bounced"


class PaymentPlanTemplate(Entity, Base):
    """A reusable plan: cash, N equal installments after a down payment, or custom lines
    (``payment_plan_template_items``). ``project_id`` null = offered for every project."""

    __tablename__ = "payment_plan_templates"
    __table_args__ = (
        live_unique("uq_payment_plan_templates_name", "project_id", "name_ar"),
        CheckConstraint(
            "down_payment_pct >= 0 AND down_payment_pct <= 100", name="down_payment_range"
        ),
        CheckConstraint(
            "maintenance_deposit_pct >= 0 AND maintenance_deposit_pct <= 100",
            name="maintenance_range",
        ),
        CheckConstraint(
            "plan_type <> 'installments' OR (installments_count >= 1 AND frequency IS NOT NULL"
            " AND down_payment_pct < 100)",
            name="installments_shape",
        ),
        CheckConstraint(
            "installments_count >= 0 AND installments_count <= 240", name="count_range"
        ),
        CheckConstraint(
            "first_due_offset_months >= 0 AND maintenance_due_offset_months >= 0",
            name="offsets_nonnegative",
        ),
    )

    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), index=True
    )
    name_ar: Mapped[str] = mapped_column(String(120), nullable=False)
    name_en: Mapped[str | None] = mapped_column(String(120))
    plan_type: Mapped[PlanType] = mapped_column(pg_enum(PlanType, "plan_type"), nullable=False)
    down_payment_pct: Mapped[Decimal] = mapped_column(
        PCT, nullable=False, default=Decimal(0), server_default="0"
    )
    installments_count: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    frequency: Mapped[Frequency | None] = mapped_column(pg_enum(Frequency, "plan_frequency"))
    first_due_offset_months: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=1, server_default="1"
    )
    maintenance_deposit_pct: Mapped[Decimal] = mapped_column(
        PCT, nullable=False, default=Decimal(0), server_default="0"
    )
    # Months after the start date the maintenance deposit falls due (often at delivery).
    maintenance_due_offset_months: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    notes: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = version_column()
    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class PaymentPlanTemplateItem(Entity, Base):
    """One line of a custom template: a share of the net price due some months after start."""

    __tablename__ = "payment_plan_template_items"
    __table_args__ = (
        live_unique("uq_payment_plan_template_items_seq", "template_id", "seq"),
        CheckConstraint("pct > 0 AND pct <= 100", name="pct_range"),
        CheckConstraint("offset_months >= 0", name="offset_nonnegative"),
        CheckConstraint("kind <> 'maintenance'", name="not_maintenance"),
    )

    template_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payment_plan_templates.id"), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    kind: Mapped[InstallmentKind] = mapped_column(
        pg_enum(InstallmentKind, "installment_kind"), nullable=False
    )
    pct: Mapped[Decimal] = mapped_column(PCT, nullable=False)
    offset_months: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    label_ar: Mapped[str | None] = mapped_column(String(120))
    label_en: Mapped[str | None] = mapped_column(String(120))


class PaymentPlan(Entity, Base):
    """The contract's schedule. Editable while the contract is a draft; frozen at signing,
    when the late-penalty policy in force is copied into ``penalty_policy``."""

    __tablename__ = "payment_plans"
    __table_args__ = (
        live_unique("uq_payment_plans_contract", "contract_id"),
        CheckConstraint("total_amount > 0", name="total_positive"),
    )

    contract_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contracts.id"), nullable=False
    )
    template_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payment_plan_templates.id")
    )
    plan_type: Mapped[PlanType] = mapped_column(pg_enum(PlanType, "plan_type"), nullable=False)
    template_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    penalty_policy: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    total_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    version: Mapped[int] = version_column()
    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class Installment(Entity, Base):
    """One due amount of the schedule. ``paid_amount`` is always the sum of its allocations;
    the payments carry the audit trail, so changes here aren't logged one by one."""

    __tablename__ = "installments"
    __audited__ = False
    __table_args__ = (
        live_unique("uq_installments_plan_seq", "payment_plan_id", "seq"),
        Index("ix_installments_contract", "contract_id"),
        Index("ix_installments_due", "due_date", "status"),
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("paid_amount >= 0 AND paid_amount <= amount", name="paid_range"),
        CheckConstraint("(status = 'paid') = (paid_amount = amount)", name="paid_iff_full"),
    )

    payment_plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payment_plans.id"), nullable=False
    )
    contract_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contracts.id"), nullable=False
    )
    seq: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    kind: Mapped[InstallmentKind] = mapped_column(
        pg_enum(InstallmentKind, "installment_kind"), nullable=False
    )
    label: Mapped[str | None] = mapped_column(String(120))
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    paid_amount: Mapped[Decimal] = mapped_column(
        MONEY, nullable=False, default=Decimal(0), server_default="0"
    )
    status: Mapped[InstallmentStatus] = mapped_column(
        pg_enum(InstallmentStatus, "installment_status"),
        nullable=False,
        default=InstallmentStatus.PENDING,
        server_default=InstallmentStatus.PENDING.value,
    )
    paid_at: Mapped[date | None] = mapped_column(Date)  # the day it became fully paid
    # When the "due soon" notice went out (phase 9); bookkeeping, not audited.
    due_notice_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def outstanding(self) -> Decimal:
        return self.amount - self.paid_amount


class ContractCharge(Entity, Base):
    """Money owed besides the schedule: a late penalty (one per installment, recomputed by
    the overdue job), an admin fee, or a transfer fee (Phase 8). Penalty amounts change
    daily and are derived, so rows aren't audited field by field: creating a manual charge
    and every waiver write explicit audit entries instead."""

    __tablename__ = "contract_charges"
    __audited__ = False
    __table_args__ = (
        Index(
            "uq_contract_charges_penalty",
            "installment_id",
            unique=True,
            postgresql_where=text("kind = 'late_penalty' AND deleted_at IS NULL"),
        ),
        Index("ix_contract_charges_contract", "contract_id"),
        CheckConstraint("amount >= 0", name="amount_nonnegative"),
        CheckConstraint("paid_amount >= 0 AND waived_amount >= 0", name="parts_nonnegative"),
        CheckConstraint("paid_amount + waived_amount <= amount", name="settled_within_amount"),
        CheckConstraint(
            "kind <> 'late_penalty' OR installment_id IS NOT NULL", name="penalty_has_installment"
        ),
        CheckConstraint(
            "waived_amount = 0 OR (waived_at IS NOT NULL AND waive_reason IS NOT NULL)",
            name="waiver_has_reason",
        ),
    )

    contract_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contracts.id"), nullable=False
    )
    kind: Mapped[ChargeKind] = mapped_column(pg_enum(ChargeKind, "charge_kind"), nullable=False)
    installment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("installments.id")
    )
    transfer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contract_transfers.id")
    )
    description: Mapped[str | None] = mapped_column(String(300))
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    accrued_through: Mapped[date | None] = mapped_column(Date)
    paid_amount: Mapped[Decimal] = mapped_column(
        MONEY, nullable=False, default=Decimal(0), server_default="0"
    )
    waived_amount: Mapped[Decimal] = mapped_column(
        MONEY, nullable=False, default=Decimal(0), server_default="0"
    )
    status: Mapped[ChargeStatus] = mapped_column(
        pg_enum(ChargeStatus, "charge_status"),
        nullable=False,
        default=ChargeStatus.OPEN,
        server_default=ChargeStatus.OPEN.value,
    )
    waived_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    waived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    waive_reason: Mapped[str | None] = mapped_column(String(300))
    version: Mapped[int] = version_column()
    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012

    @property
    def outstanding(self) -> Decimal:
        return self.amount - self.paid_amount - self.waived_amount


class Payment(Entity, Base):
    """One movement of money. Never updated except for its cheque status; never deleted."""

    __tablename__ = "payments"
    __table_args__ = (
        live_unique("uq_payments_receipt_number", "receipt_number"),
        live_unique(
            "uq_payments_reversal_of", "reversal_of_id", where="reversal_of_id IS NOT NULL"
        ),
        Index("ix_payments_contract", "contract_id"),
        Index("ix_payments_reservation", "reservation_id"),
        Index("ix_payments_paid_on", "paid_on"),
        CheckConstraint(
            "(kind = 'receipt' AND amount > 0) OR (kind = 'refund' AND amount < 0)"
            " OR (kind = 'reversal' AND amount <> 0)",
            name="amount_sign",
        ),
        CheckConstraint("(kind = 'reversal') = (reversal_of_id IS NOT NULL)", name="reversal_link"),
        CheckConstraint("contract_id IS NOT NULL OR reservation_id IS NOT NULL", name="has_owner"),
        # Only a received cheque has a cheque status; a reversal copies the method only.
        CheckConstraint(
            "CASE WHEN kind = 'receipt' THEN (method = 'cheque') = (cheque_status IS NOT NULL)"
            " ELSE cheque_status IS NULL END",
            name="cheque_has_status",
        ),
        CheckConstraint(
            "method <> 'cheque' OR kind <> 'receipt' OR cheque_number IS NOT NULL",
            name="cheque_has_number",
        ),
        # A signed contract's money goes back only through its cancellation; a refund's
        # reversal keeps the link so the refunded total is one sum.
        CheckConstraint(
            "kind <> 'refund' OR contract_id IS NULL OR cancellation_id IS NOT NULL",
            name="contract_refund_has_cancellation",
        ),
        CheckConstraint(
            "cancellation_id IS NULL OR kind IN ('refund', 'reversal')",
            name="cancellation_only_refunds",
        ),
        Index(
            "ix_payments_cancellation",
            "cancellation_id",
            postgresql_where=text("cancellation_id IS NOT NULL"),
        ),
    )

    receipt_number: Mapped[str] = mapped_column(String(30), nullable=False)
    kind: Mapped[PaymentKind] = mapped_column(pg_enum(PaymentKind, "payment_kind"), nullable=False)
    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id"), nullable=False, index=True
    )
    contract_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contracts.id")
    )
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("reservations.id")
    )
    cancellation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contract_cancellations.id")
    )
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    paid_on: Mapped[date] = mapped_column(Date, nullable=False)
    method: Mapped[PaymentMethod] = mapped_column(
        pg_enum(PaymentMethod, "payment_channel"), nullable=False
    )
    bank_reference: Mapped[str | None] = mapped_column(String(80))
    cheque_number: Mapped[str | None] = mapped_column(String(40))
    cheque_bank: Mapped[str | None] = mapped_column(String(80))
    cheque_due_date: Mapped[date | None] = mapped_column(Date)
    cheque_status: Mapped[ChequeStatus | None] = mapped_column(
        pg_enum(ChequeStatus, "cheque_status")
    )
    cheque_settled_on: Mapped[date | None] = mapped_column(Date)
    recorded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    reversal_of_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payments.id")
    )
    notes: Mapped[str | None] = mapped_column(String(500))
    version: Mapped[int] = version_column()
    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class PaymentAllocation(UUIDPrimaryKey, Base):
    """What a payment paid for. Append-only: a reversal or bounced cheque adds negative rows
    dated the day the money went back, so the history of each installment's balance (which
    late penalties are computed from) is never rewritten."""

    __tablename__ = "payment_allocations"
    __audited__ = False  # the payment carries the audit entry
    __table_args__ = (
        CheckConstraint("num_nonnulls(installment_id, charge_id) = 1", name="one_target"),
        CheckConstraint("amount <> 0", name="amount_nonzero"),
        Index("ix_payment_allocations_payment", "payment_id"),
        Index("ix_payment_allocations_installment", "installment_id"),
        Index("ix_payment_allocations_charge", "charge_id"),
    )

    payment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payments.id"), nullable=False
    )
    installment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("installments.id")
    )
    charge_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contract_charges.id")
    )
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    allocated_on: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
