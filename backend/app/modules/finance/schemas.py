from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.modules.finance.models import (
    ChargeKind,
    ChargeStatus,
    ChequeStatus,
    Frequency,
    InstallmentKind,
    InstallmentStatus,
    PaymentKind,
    PaymentMethod,
    PlanType,
)
from app.modules.leads.schemas import ORMModel
from app.modules.sales.models import ContractStatus
from app.modules.sales.schemas import NonNegativeMoney, PositiveMoney, SaleContext, ShortText

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Ref = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
ChequeNo = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Pct = Annotated[Decimal, Field(ge=0, le=100, max_digits=7, decimal_places=4)]
ItemPct = Annotated[Decimal, Field(gt=0, le=100, max_digits=7, decimal_places=4)]
Months = Annotated[int, Field(ge=0, le=360)]

# ---------------- templates ----------------


class TemplateItemIn(BaseModel):
    kind: InstallmentKind
    pct: ItemPct
    offset_months: Months
    label_ar: Label | None = None
    label_en: Label | None = None

    @model_validator(mode="after")
    def _not_maintenance(self) -> Self:
        if self.kind is InstallmentKind.MAINTENANCE:
            msg = "maintenance comes from maintenance_deposit_pct, not a line"
            raise ValueError(msg)
        return self


class TemplateItemOut(ORMModel):
    id: uuid.UUID
    seq: int
    kind: InstallmentKind
    pct: Decimal
    offset_months: int
    label_ar: str | None
    label_en: str | None


class TemplateFields(BaseModel):
    down_payment_pct: Pct = Decimal(0)
    installments_count: Annotated[int, Field(ge=0, le=240)] = 0
    frequency: Frequency | None = None
    first_due_offset_months: Months = 1
    maintenance_deposit_pct: Pct = Decimal(0)
    maintenance_due_offset_months: Months = 0
    is_active: bool = True
    notes: Notes | None = None


class TemplateCreate(TemplateFields):
    project_id: uuid.UUID | None = Field(None, description="Empty = offered in every project")
    name_ar: Name
    name_en: Name | None = None
    plan_type: PlanType
    items: list[TemplateItemIn] = Field(default_factory=list, max_length=120)


class TemplateUpdate(BaseModel):
    version: int
    name_ar: Name | None = None
    name_en: Name | None = None
    down_payment_pct: Pct | None = None
    installments_count: Annotated[int, Field(ge=0, le=240)] | None = None
    frequency: Frequency | None = None
    first_due_offset_months: Months | None = None
    maintenance_deposit_pct: Pct | None = None
    maintenance_due_offset_months: Months | None = None
    is_active: bool | None = None
    notes: Notes | None = None
    items: list[TemplateItemIn] | None = Field(None, max_length=120)


class TemplateOut(ORMModel):
    id: uuid.UUID
    project_id: uuid.UUID | None
    project_name_ar: str | None = None
    project_name_en: str | None = None
    name_ar: str
    name_en: str | None
    plan_type: PlanType
    down_payment_pct: Decimal
    installments_count: int
    frequency: Frequency | None
    first_due_offset_months: int
    maintenance_deposit_pct: Decimal
    maintenance_due_offset_months: int
    is_active: bool
    notes: str | None
    items: list[TemplateItemOut] = Field(default_factory=list)
    created_at: datetime
    version: int


class TemplatePreview(BaseModel):
    net_price: PositiveMoney
    maintenance: NonNegativeMoney = Decimal(0)
    start_date: date


# ---------------- contract plans ----------------


class LineIn(BaseModel):
    kind: InstallmentKind = InstallmentKind.INSTALLMENT
    due_date: date
    amount: PositiveMoney
    label: Label | None = None


class LineOut(BaseModel):
    seq: int
    kind: InstallmentKind
    due_date: date
    amount: Decimal
    label: str | None = None


class PlanSet(BaseModel):
    """Choose the contract's plan: a template from a start date, or explicit lines that add
    up to the net price plus the maintenance deposit."""

    version: int = Field(description="The contract's version")
    template_id: uuid.UUID | None = None
    start_date: date
    lines: list[LineIn] | None = Field(None, min_length=1, max_length=240)

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if (self.template_id is None) == (self.lines is None):
            msg = "give template_id or lines"
            raise ValueError(msg)
        return self


class PlanPreview(BaseModel):
    template_id: uuid.UUID
    start_date: date


class PlanPreviewOut(BaseModel):
    net_price: Decimal
    maintenance: Decimal
    total: Decimal
    lines: list[LineOut]


class InstallmentOut(ORMModel):
    id: uuid.UUID
    contract_id: uuid.UUID
    seq: int
    kind: InstallmentKind
    label: str | None
    due_date: date
    amount: Decimal
    paid_amount: Decimal
    status: InstallmentStatus
    paid_at: date | None
    penalty_outstanding: Decimal = Decimal(0)


class PlanOut(ORMModel):
    id: uuid.UUID
    contract_id: uuid.UUID
    template_id: uuid.UUID | None
    template_name_ar: str | None = None
    template_name_en: str | None = None
    plan_type: PlanType
    penalty_policy: dict[str, object] | None
    total_amount: Decimal
    start_date: date
    version: int


# ---------------- charges ----------------


class ChargeCreate(BaseModel):
    kind: Literal[ChargeKind.ADMIN_FEE, ChargeKind.OTHER]
    amount: PositiveMoney
    due_date: date
    description: ShortText


class ChargeWaive(BaseModel):
    version: int
    amount: PositiveMoney | None = Field(None, description="Empty = everything still owed")
    reason: ShortText


class ChargeOut(ORMModel):
    id: uuid.UUID
    contract_id: uuid.UUID
    kind: ChargeKind
    installment_id: uuid.UUID | None
    installment_seq: int | None = None
    description: str | None
    due_date: date
    amount: Decimal
    accrued_through: date | None
    paid_amount: Decimal
    waived_amount: Decimal
    outstanding: Decimal
    status: ChargeStatus
    waived_by_id: uuid.UUID | None
    waived_by_name: str | None = None
    waived_at: datetime | None
    waive_reason: str | None
    version: int


# ---------------- payments ----------------


class MoneyIn(BaseModel):
    paid_on: date | None = Field(None, description="Defaults to today (Cairo); not in the future")
    method: PaymentMethod
    bank_reference: Ref | None = None
    notes: Notes | None = None


class PaymentCreate(MoneyIn):
    amount: PositiveMoney
    cheque_number: ChequeNo | None = None
    cheque_bank: Ref | None = None
    cheque_due_date: date | None = None

    @model_validator(mode="after")
    def _cheque(self) -> Self:
        if self.method is PaymentMethod.CHEQUE and self.cheque_number is None:
            msg = "a cheque needs its number"
            raise ValueError(msg)
        return self


class RefundCreate(MoneyIn):
    amount: PositiveMoney = Field(description="How much goes back to the client (positive)")
    reason: ShortText

    @model_validator(mode="after")
    def _no_cheque(self) -> Self:
        if self.method is PaymentMethod.CHEQUE:
            msg = "refunds are paid in cash or by transfer"
            raise ValueError(msg)
        return self


class PaymentReverse(BaseModel):
    version: int
    reason: ShortText


class ChequeAction(BaseModel):
    version: int
    action: Literal["clear", "bounce"]
    on: date | None = Field(None, description="Defaults to today (Cairo)")
    reason: ShortText | None = None


class AllocationOut(BaseModel):
    installment_id: uuid.UUID | None
    installment_seq: int | None
    charge_id: uuid.UUID | None
    charge_kind: ChargeKind | None
    amount: Decimal
    allocated_on: date


class PaymentOut(ORMModel, SaleContext):
    id: uuid.UUID
    receipt_number: str
    kind: PaymentKind
    contact_id: uuid.UUID
    contract_id: uuid.UUID | None
    contract_number: str | None = None
    reservation_id: uuid.UUID | None
    reservation_number: str | None = None
    amount: Decimal
    paid_on: date
    method: PaymentMethod
    bank_reference: str | None
    cheque_number: str | None
    cheque_bank: str | None
    cheque_due_date: date | None
    cheque_status: ChequeStatus | None
    cheque_settled_on: date | None
    reversal_of_id: uuid.UUID | None
    reversed_by_id: uuid.UUID | None = None
    recorded_by_id: uuid.UUID | None
    recorded_by_name: str | None = None
    notes: str | None
    allocated: Decimal = Decimal(0)
    created_at: datetime
    version: int


class PaymentDetail(PaymentOut):
    allocations: list[AllocationOut] = Field(default_factory=list)


# ---------------- statement and collections ----------------


class StatementTotals(BaseModel):
    plan_total: Decimal
    paid: Decimal
    outstanding: Decimal
    overdue: Decimal
    penalties_outstanding: Decimal
    charges_outstanding: Decimal
    credit: Decimal = Field(description="Money received but not allocated to anything")
    pending_cheques: Decimal
    next_due_date: date | None
    next_due_amount: Decimal | None


class StatementParty(BaseModel):
    name_ar: str
    name_en: str | None
    share_pct: Decimal
    national_id_masked: str | None = None
    # Ownership period (a transfer ends one and starts the next); payments dated before a
    # former owner's ``valid_to`` were theirs.
    valid_from: date | None = None
    valid_to: date | None = None


class Statement(BaseModel):
    contract_id: uuid.UUID
    contract_number: str
    contract_status: ContractStatus
    contract_date: date
    signed_at: datetime | None
    fully_paid_at: datetime | None
    project_name_ar: str | None
    project_name_en: str | None
    building_code: str | None
    unit_code: str | None
    client_name_ar: str | None
    client_name_en: str | None
    client_phone: str | None
    parties: list[StatementParty]
    former_parties: list[StatementParty] = Field(default_factory=list)
    list_price: Decimal
    discount_amount: Decimal
    net_price: Decimal
    maintenance_deposit: Decimal
    plan: PlanOut | None
    installments: list[InstallmentOut]
    charges: list[ChargeOut]
    payments: list[PaymentOut]
    totals: StatementTotals
    as_of: date
    # What the caller may do, so the contract page doesn't repeat the rules.
    can_edit_plan: bool = False
    can_record: bool = False
    can_reverse: bool = False
    can_waive: bool = False


class CollectionRow(InstallmentOut, SaleContext):
    contract_number: str
    days_overdue: int = 0


class CollectionsSummary(BaseModel):
    overdue_count: int
    overdue_amount: Decimal
    due_next_30_days: Decimal
    penalties_outstanding: Decimal
    pending_cheques_count: int
    pending_cheques_amount: Decimal
    collected_this_month: Decimal


class OverdueRunOut(BaseModel):
    contracts: int
    installments_overdue: int
    penalties_changed: int
