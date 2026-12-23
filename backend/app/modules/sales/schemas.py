from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.modules.inventory.models import UnitStatus
from app.modules.leads.schemas import ORMModel
from app.modules.sales.models import (
    ApprovalKind,
    ApprovalStatus,
    ContractStatus,
    HoldStatus,
    ReservationStatus,
)

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Receipt = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
PositiveMoney = Annotated[
    Decimal, Field(gt=0, le=Decimal("999999999999.99"), max_digits=14, decimal_places=2)
]
NonNegativeMoney = Annotated[
    Decimal, Field(ge=0, le=Decimal("999999999999.99"), max_digits=14, decimal_places=2)
]
# Cheques for a deposit are recorded after signing, as contract payments.
DepositMethod = Literal["cash", "bank_transfer", "card", "instapay"]
Share = Annotated[Decimal, Field(gt=0, le=100, max_digits=5, decimal_places=2)]


class SaleContext(BaseModel):
    """Names a list or a card shows next to a hold, reservation or contract."""

    contact_name_ar: str | None = None
    contact_name_en: str | None = None
    contact_phone: str | None = None
    project_id: uuid.UUID | None = None
    project_name_ar: str | None = None
    project_name_en: str | None = None
    unit_code: str | None = None
    building_code: str | None = None
    agent_id: uuid.UUID | None = None
    agent_name: str | None = None


# ---------------- holds ----------------


class HoldCreate(BaseModel):
    unit_id: uuid.UUID
    lead_id: uuid.UUID
    notes: ShortText | None = None


class HoldRelease(BaseModel):
    version: int
    reason: ShortText | None = None


class HoldOut(ORMModel, SaleContext):
    id: uuid.UUID
    unit_id: uuid.UUID
    lead_id: uuid.UUID
    held_by_id: uuid.UUID
    expires_at: datetime
    status: HoldStatus
    closed_at: datetime | None
    release_reason: str | None
    notes: str | None
    created_at: datetime
    version: int


# ---------------- reservations ----------------


class ReservationCreate(BaseModel):
    """Reserve a unit for a lead. When the lead holds the unit, the hold becomes the
    reservation; otherwise the unit must be available."""

    unit_id: uuid.UUID
    lead_id: uuid.UUID
    deposit_amount: PositiveMoney
    deposit_method: DepositMethod = Field(
        "cash", description="How the deposit was paid; it is recorded as a payment receipt"
    )
    deposit_reference: Receipt | None = Field(
        None, description="Bank transfer, card or InstaPay reference"
    )
    receipt_number: Receipt | None = Field(None, description="The paper receipt's number")
    reserved_at: datetime | None = Field(None, description="Defaults to now; not in the future")
    notes: Notes | None = None


class ReservationUpdate(BaseModel):
    version: int
    receipt_number: Receipt | None = None
    expires_at: datetime | None = Field(None, description="Extend (or shorten) the validity")
    notes: Notes | None = None


class ReservationCancel(BaseModel):
    version: int
    reason: ShortText


class ReservationOut(ORMModel, SaleContext):
    id: uuid.UUID
    reservation_number: str
    unit_id: uuid.UUID
    lead_id: uuid.UUID
    contact_id: uuid.UUID
    hold_id: uuid.UUID | None
    price_list_id: uuid.UUID | None
    unit_price_snapshot: Decimal
    deposit_amount: Decimal
    receipt_number: str | None
    reserved_at: datetime
    expires_at: datetime
    status: ReservationStatus
    closed_at: datetime | None
    cancel_reason: str | None
    notes: str | None
    created_at: datetime
    created_by_id: uuid.UUID | None
    version: int
    contract_id: uuid.UUID | None = None
    deposit_payment_id: uuid.UUID | None = None
    deposit_receipt_number: str | None = None
    deposit_refunded: Decimal = Decimal(0)


# ---------------- contracts ----------------


class PartyIn(BaseModel):
    contact_id: uuid.UUID
    share_pct: Share


class ContractCreate(BaseModel):
    """A contract from an active reservation (``reservation_id``), or directly for a lead
    and a unit (a cash deal without a reservation: ``lead_id`` + ``unit_id``)."""

    reservation_id: uuid.UUID | None = None
    lead_id: uuid.UUID | None = None
    unit_id: uuid.UUID | None = None
    contract_date: date | None = Field(None, description="Defaults to today (Cairo)")
    delivery_date: date | None = None
    discount_amount: NonNegativeMoney = Decimal(0)
    maintenance_deposit: NonNegativeMoney = Decimal(0)
    parties: list[PartyIn] | None = Field(
        None,
        max_length=6,
        description="Buyers and their shares (total 100). Defaults to the lead's contact, 100%.",
    )
    notes: Notes | None = None

    @model_validator(mode="after")
    def _source(self) -> Self:
        direct = self.lead_id is not None and self.unit_id is not None
        if self.reservation_id is not None and (self.lead_id or self.unit_id):
            msg = "Give either reservation_id or lead_id and unit_id, not both"
            raise ValueError(msg)
        if self.reservation_id is None and not direct:
            msg = "Give reservation_id, or lead_id and unit_id"
            raise ValueError(msg)
        return self


class ContractUpdate(BaseModel):
    version: int
    contract_date: date | None = None
    delivery_date: date | None = None
    discount_amount: NonNegativeMoney | None = None
    maintenance_deposit: NonNegativeMoney | None = None
    parties: list[PartyIn] | None = Field(None, max_length=6)
    notes: Notes | None = None
    approval_notes: ShortText | None = Field(
        None, description="Sent with the approval request when the new discount needs one"
    )


class ContractSign(BaseModel):
    version: int
    signed_at: datetime | None = Field(None, description="Defaults to now; not in the future")
    signed_document_id: uuid.UUID | None = None


class ContractVoid(BaseModel):
    version: int
    reason: ShortText


class SignedDocument(BaseModel):
    version: int
    document_id: uuid.UUID | None


class PartyOut(ORMModel):
    id: uuid.UUID
    contact_id: uuid.UUID
    share_pct: Decimal
    is_primary: bool
    valid_from: date
    valid_to: date | None
    contact_name_ar: str | None = None
    contact_name_en: str | None = None


class ApprovalBrief(ORMModel):
    id: uuid.UUID
    kind: ApprovalKind
    status: ApprovalStatus
    required_discount_pct: Decimal | None
    cancellation_id: uuid.UUID | None = None
    transfer_id: uuid.UUID | None = None
    requested_by_id: uuid.UUID
    requested_at: datetime
    request_notes: str | None
    decided_by_id: uuid.UUID | None
    decided_at: datetime | None
    decision_notes: str | None
    requested_by_name: str | None = None
    decided_by_name: str | None = None


class ContractOut(ORMModel, SaleContext):
    id: uuid.UUID
    contract_number: str
    unit_id: uuid.UUID
    lead_id: uuid.UUID
    contact_id: uuid.UUID
    reservation_id: uuid.UUID | None
    price_list_id: uuid.UUID | None
    contract_date: date
    delivery_date: date | None
    list_price: Decimal
    discount_amount: Decimal
    discount_pct: Decimal
    net_price: Decimal
    maintenance_deposit: Decimal
    status: ContractStatus
    discount_approval_id: uuid.UUID | None
    signed_at: datetime | None
    signed_by_id: uuid.UUID | None
    signed_document_id: uuid.UUID | None
    fully_paid_at: datetime | None = None
    handed_over_at: datetime | None = None
    cancelled_at: datetime | None
    cancel_reason: str | None
    notes: str | None
    created_at: datetime
    created_by_id: uuid.UUID | None
    version: int


class ContractDetail(ContractOut):
    parties: list[PartyOut] = Field(default_factory=list)
    approvals: list[ApprovalBrief] = Field(default_factory=list)
    reservation_number: str | None = None
    deposit_amount: Decimal | None = None
    # What the caller may do next, so screens don't repeat the rules.
    can_sign: bool = False
    sign_blocked_reason: str | None = None
    my_discount_limit: Decimal | None = None


# ---------------- approvals ----------------


class ApprovalDecision(BaseModel):
    version: int
    notes: ShortText | None = None


class ApprovalRejection(BaseModel):
    version: int
    notes: ShortText


class ApprovalOut(ApprovalBrief, SaleContext):
    contract_id: uuid.UUID
    contract_number: str | None = None
    list_price: Decimal | None = None
    discount_amount: Decimal | None = None
    net_price: Decimal | None = None
    version: int
    can_decide: bool = False


# ---------------- a lead's or a unit's sale ----------------


class LeadSales(BaseModel):
    holds: list[HoldOut]
    reservations: list[ReservationOut]
    contracts: list[ContractOut]


class OccupancyOut(BaseModel):
    """Who holds a unit now. Lead and buyer are left out when the caller can't see the lead."""

    unit_id: uuid.UUID
    stage: UnitStatus
    since: datetime
    visible: bool
    lead_id: uuid.UUID | None = None
    contact_name_ar: str | None = None
    contact_name_en: str | None = None
    agent_name: str | None = None
    hold: HoldOut | None = None
    reservation: ReservationOut | None = None
    contract: ContractOut | None = None
