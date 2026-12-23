from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Self

from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.modules.finance.models import PaymentMethod
from app.modules.finance.schemas import ChequeNo, MoneyIn
from app.modules.leads.schemas import ORMModel
from app.modules.lifecycle.models import CancellationStatus, TransferStatus
from app.modules.sales.schemas import (
    NonNegativeMoney,
    Notes,
    PartyIn,
    PositiveMoney,
    SaleContext,
    ShortText,
)

ReasonName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Pct = Annotated[Decimal, Field(ge=0, le=100, max_digits=5, decimal_places=2)]


# ---------------- cancellation reasons ----------------


class CancellationReasonOut(ORMModel):
    id: uuid.UUID
    code: str | None
    name_ar: str
    name_en: str | None
    is_active: bool
    sort_order: int
    version: int


class CancellationReasonCreate(BaseModel):
    name_ar: ReasonName
    name_en: ReasonName | None = None
    sort_order: int = Field(default=100, ge=0, le=999)


class CancellationReasonUpdate(BaseModel):
    version: int
    name_ar: ReasonName | None = None
    name_en: ReasonName | None = None
    is_active: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=999)


# ---------------- cancellation ----------------


class CancellationQuote(BaseModel):
    """What cancelling would mean today: the money received and the default deduction."""

    total_paid: Decimal
    penalty_pct: Decimal
    penalty_amount: Decimal
    refund_amount: Decimal
    pending_cheques: int
    blocked_reason: str | None = None


class CancellationRequest(BaseModel):
    contract_version: int
    reason_id: uuid.UUID
    reason_notes: Notes | None = None
    penalty_pct: Pct | None = Field(
        None, description="Deduction as % of the money received; defaults to the setting"
    )
    document_id: uuid.UUID | None = None


class CancellationApprove(BaseModel):
    """The approver may change the deduction: give either ``penalty_pct`` or
    ``refund_amount`` (not both); leave both out to keep the requested %."""

    version: int
    penalty_pct: Pct | None = None
    refund_amount: NonNegativeMoney | None = None
    notes: ShortText | None = None

    @model_validator(mode="after")
    def _one_override(self) -> Self:
        if self.penalty_pct is not None and self.refund_amount is not None:
            msg = "give the deduction % or the refund amount, not both"
            raise ValueError(msg)
        return self


class CancellationReject(BaseModel):
    version: int
    notes: ShortText


class CancellationWithdraw(BaseModel):
    version: int
    reason: ShortText | None = None


class CancellationRefundCreate(MoneyIn):
    amount: PositiveMoney = Field(description="How much goes back to the client (positive)")
    cheque_number: ChequeNo | None = Field(None, description="The cheque we issued, if any")
    cheque_bank: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] | None = (
        None
    )

    @model_validator(mode="after")
    def _cheque(self) -> Self:
        if self.method is PaymentMethod.CHEQUE and self.cheque_number is None:
            msg = "a cheque needs its number"
            raise ValueError(msg)
        return self


class RefundOut(ORMModel):
    id: uuid.UUID
    receipt_number: str
    kind: str
    amount: Decimal
    paid_on: date
    method: PaymentMethod
    bank_reference: str | None
    cheque_number: str | None
    reversal_of_id: uuid.UUID | None
    notes: str | None
    created_at: datetime
    recorded_by_name: str | None = None
    reversed_by_id: uuid.UUID | None = None
    version: int


class CancellationOut(ORMModel, SaleContext):
    id: uuid.UUID
    contract_id: uuid.UUID
    contract_number: str | None = None
    reason_id: uuid.UUID
    reason_name_ar: str | None = None
    reason_name_en: str | None = None
    reason_notes: str | None
    total_paid: Decimal
    penalty_pct: Decimal
    penalty_amount: Decimal
    refund_amount: Decimal
    refunded_amount: Decimal
    status: CancellationStatus
    requested_by_id: uuid.UUID
    requested_by_name: str | None = None
    requested_at: datetime
    effective_at: datetime | None
    refunded_at: datetime | None
    document_id: uuid.UUID | None
    approval_id: uuid.UUID | None = None
    decided_by_name: str | None = None
    decided_at: datetime | None = None
    decision_notes: str | None = None
    version: int


class CancellationDetail(CancellationOut):
    refunds: list[RefundOut] = Field(default_factory=list)
    can_decide: bool = False
    can_withdraw: bool = False
    can_refund: bool = False


# ---------------- transfer ----------------


class TransferQuote(BaseModel):
    transfer_fee: Decimal
    fee_mode: str
    fee_value: Decimal
    remaining_balance: Decimal
    overdue_amount: Decimal
    blocked_reason: str | None = None


class TransferRequest(BaseModel):
    contract_version: int
    parties: list[PartyIn] = Field(
        min_length=1, max_length=10, description="New buyers; the first is the primary buyer"
    )
    effective_date: date
    transfer_fee: NonNegativeMoney | None = Field(
        None, description="Defaults to the transfer_fee setting"
    )
    document_id: uuid.UUID | None = None
    notes: Notes | None = None


class TransferDecision(BaseModel):
    version: int
    notes: ShortText | None = None


class TransferReject(BaseModel):
    version: int
    notes: ShortText


class TransferParty(BaseModel):
    contact_id: uuid.UUID
    share_pct: Decimal
    is_primary: bool
    name_ar: str | None = None
    name_en: str | None = None


class TransferOut(ORMModel, SaleContext):
    id: uuid.UUID
    transfer_number: str
    contract_id: uuid.UUID
    contract_number: str | None = None
    from_parties: list[TransferParty]
    to_parties: list[TransferParty]
    transfer_fee: Decimal
    remaining_balance: Decimal
    effective_date: date
    document_id: uuid.UUID | None
    status: TransferStatus
    requested_by_id: uuid.UUID
    requested_by_name: str | None = None
    requested_at: datetime
    completed_at: datetime | None
    notes: str | None
    approval_id: uuid.UUID | None = None
    decided_by_name: str | None = None
    decided_at: datetime | None = None
    decision_notes: str | None = None
    can_decide: bool = False
    can_withdraw: bool = False
    version: int


# ---------------- handover ----------------


class HandoverCreate(BaseModel):
    contract_version: int
    handed_over_on: date | None = Field(None, description="Defaults to today (Cairo)")
    document_id: uuid.UUID | None = None
    notes: Notes | None = None


class ContractLifecycle(BaseModel):
    """Everything the contract page shows about cancellation, transfers and handover."""

    contract_id: uuid.UUID
    contract_status: str
    handed_over_at: datetime | None
    handed_over_by_name: str | None
    handover_document_id: uuid.UUID | None
    handover_notes: str | None
    fully_paid_at: datetime | None
    cancellation: CancellationDetail | None
    past_cancellations: list[CancellationOut]
    transfers: list[TransferOut]
    can_request_cancellation: bool
    can_request_transfer: bool
    can_handover: bool
    cancellation_blocked_reason: str | None = None
    transfer_blocked_reason: str | None = None
    handover_blocked_reason: str | None = None
