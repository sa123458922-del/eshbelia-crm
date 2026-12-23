from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.modules.brokers.models import BrokerStatus, CommissionBasis, CommissionStatus
from app.modules.contacts.schemas import Name, RawPhone, Reason
from app.modules.inventory.models import Finishing, UnitType
from app.modules.leads.models import LeadStage, PaymentMethod
from app.modules.leads.schemas import ORMModel
from app.modules.sales.models import ContractStatus
from app.modules.users.schemas import Email

Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
Address = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
ShortNotes = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Ref = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
RatePct = Annotated[Decimal, Field(gt=0, le=100, max_digits=7, decimal_places=4)]
AdjustPct = Annotated[Decimal, Field(ge=0, le=100, max_digits=7, decimal_places=4)]
Pct = Annotated[Decimal, Field(ge=0, le=100, max_digits=7, decimal_places=4)]


def _check_range(start: date | None, end: date | None, field: str) -> None:
    if start is not None and end is not None and end < start:
        msg = f"{field} is before the start date"
        raise ValueError(msg)


# ---------------- companies ----------------


class CompanyCreate(BaseModel):
    name_ar: Name
    name_en: Name | None = None
    commercial_register_no: Code | None = None
    tax_card_no: Code | None = None
    phone: RawPhone | None = None
    email: Email | None = None
    address: Address | None = None
    status: BrokerStatus = BrokerStatus.ACTIVE
    agreement_start: date | None = None
    agreement_end: date | None = None
    notes: Notes | None = None

    @model_validator(mode="after")
    def _dates(self) -> Self:
        _check_range(self.agreement_start, self.agreement_end, "agreement_end")
        return self


class CompanyUpdate(BaseModel):
    version: int
    name_ar: Name | None = None
    name_en: Name | None = None
    commercial_register_no: Code | None = None
    tax_card_no: Code | None = None
    phone: RawPhone | None = None
    email: Email | None = None
    address: Address | None = None
    status: BrokerStatus | None = None
    agreement_start: date | None = None
    agreement_end: date | None = None
    notes: Notes | None = None


class CompanyStats(BaseModel):
    agents: int = 0
    active_agents: int = 0
    leads: int = 0
    open_leads: int = 0
    contracts: int = Field(0, description="Signed contracts of the company's leads")
    commissions_due: Decimal = Field(
        Decimal(0), description="Eligible and approved commissions not paid yet"
    )
    commissions_paid: Decimal = Decimal(0)


class CompanyOut(ORMModel):
    id: uuid.UUID
    name_ar: str
    name_en: str | None
    commercial_register_no: str | None
    tax_card_no: str | None
    phone_e164: str | None
    email: str | None
    address: str | None
    status: BrokerStatus
    agreement_start: date | None
    agreement_end: date | None
    notes: str | None
    created_at: datetime
    version: int
    stats: CompanyStats = Field(default_factory=CompanyStats)


class AgentLogin(BaseModel):
    user_id: uuid.UUID
    email: str
    is_active: bool
    last_login_at: datetime | None


class AgentOut(ORMModel):
    id: uuid.UUID
    broker_company_id: uuid.UUID
    full_name_ar: str
    full_name_en: str | None
    phone_e164: str
    email: str | None
    is_active: bool
    created_at: datetime
    version: int
    leads: int = 0
    login: AgentLogin | None = None


class CompanyDetail(CompanyOut):
    agents: list[AgentOut] = Field(default_factory=list)


class AgentOption(BaseModel):
    id: uuid.UUID
    full_name_ar: str
    full_name_en: str | None


class CompanyOption(BaseModel):
    """For pickers (lead form, rules): active companies and their active agents."""

    id: uuid.UUID
    name_ar: str
    name_en: str | None
    status: BrokerStatus
    agents: list[AgentOption]


class AgentCreate(BaseModel):
    full_name_ar: Name
    full_name_en: Name | None = None
    phone: RawPhone
    email: Email | None = None
    is_active: bool = True


class AgentUpdate(BaseModel):
    version: int
    full_name_ar: Name | None = None
    full_name_en: Name | None = None
    phone: RawPhone | None = None
    email: Email | None = None
    is_active: bool | None = None


# ---------------- commission rules ----------------


class RuleCreate(BaseModel):
    project_id: uuid.UUID | None = Field(None, description="Empty: every project")
    broker_company_id: uuid.UUID | None = Field(None, description="Empty: every broker")
    unit_type: UnitType | None = Field(None, description="Empty: every unit type")
    rate_pct: RatePct
    basis: CommissionBasis = CommissionBasis.NET_PRICE
    eligible_after_collected_pct: Pct = Field(
        Decimal(0), description="Share of the price the buyer must have paid first"
    )
    effective_from: date
    effective_to: date | None = None
    notes: ShortNotes | None = None

    @model_validator(mode="after")
    def _dates(self) -> Self:
        _check_range(self.effective_from, self.effective_to, "effective_to")
        return self


class RuleUpdate(BaseModel):
    """The scope (project, company, unit type) is fixed; make a new rule to change it."""

    version: int
    rate_pct: RatePct | None = None
    basis: CommissionBasis | None = None
    eligible_after_collected_pct: Pct | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    notes: ShortNotes | None = None


class RuleOut(ORMModel):
    id: uuid.UUID
    project_id: uuid.UUID | None
    project_name_ar: str | None = None
    project_name_en: str | None = None
    broker_company_id: uuid.UUID | None
    company_name_ar: str | None = None
    company_name_en: str | None = None
    unit_type: UnitType | None
    rate_pct: Decimal
    basis: CommissionBasis
    eligible_after_collected_pct: Decimal
    effective_from: date
    effective_to: date | None
    notes: str | None
    in_effect: bool = Field(False, description="Valid today (Cairo)")
    commissions: int = Field(0, description="Commissions made with this rule")
    created_at: datetime
    version: int


# ---------------- commissions ----------------


class CommissionOut(BaseModel):
    id: uuid.UUID
    contract_id: uuid.UUID
    contract_number: str
    contract_status: ContractStatus
    contract_date: date
    project_id: uuid.UUID
    project_name_ar: str
    project_name_en: str | None
    unit_code: str
    client_name_ar: str | None
    client_name_en: str | None
    broker_company_id: uuid.UUID
    company_name_ar: str
    company_name_en: str | None
    broker_agent_id: uuid.UUID | None
    agent_name_ar: str | None
    agent_name_en: str | None
    commission_rule_id: uuid.UUID | None
    basis: CommissionBasis
    base_amount: Decimal
    rate_pct: Decimal
    amount: Decimal
    eligible_after_collected_pct: Decimal
    collected_pct: Decimal = Field(description="Share of the net price the buyer has paid")
    status: CommissionStatus
    eligible_at: datetime | None
    approved_at: datetime | None
    approved_by_name: str | None
    paid_at: datetime | None
    paid_on: date | None
    payment_reference: str | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    clawback_due_at: datetime | None = None
    clawed_back_on: date | None = None
    clawback_reference: str | None = None
    notes: str | None
    created_at: datetime
    version: int


class CommissionTotals(BaseModel):
    status: CommissionStatus
    count: int
    amount: Decimal


class CommissionApprove(BaseModel):
    version: int
    notes: ShortNotes | None = None


class CommissionPay(BaseModel):
    version: int
    paid_on: date
    payment_reference: Ref


class CommissionClawback(BaseModel):
    """The broker paid back a commission whose contract was cancelled after payout."""

    version: int
    clawed_back_on: date
    clawback_reference: Ref


class CommissionCancel(BaseModel):
    version: int
    reason: Reason


class CommissionAdjust(BaseModel):
    """Set the agreed rate before approval (no rule matched, or a negotiated deal)."""

    version: int
    rate_pct: AdjustPct
    basis: CommissionBasis | None = None
    reason: Reason


# ---------------- portal ----------------


class PortalCompany(BaseModel):
    id: uuid.UUID
    name_ar: str
    name_en: str | None
    status: BrokerStatus
    agreement_end: date | None


class PortalMe(BaseModel):
    agent_id: uuid.UUID
    full_name_ar: str
    full_name_en: str | None
    phone_e164: str
    company: PortalCompany
    protection_days: int
    leads: int
    open_leads: int
    contracts: int
    commissions_due: Decimal
    commissions_paid: Decimal


class PortalProject(BaseModel):
    id: uuid.UUID
    code: str
    name_ar: str
    name_en: str | None
    city: str
    district: str | None
    expected_delivery_date: date | None
    available_units: int
    price_from: Decimal | None


class PortalUnit(BaseModel):
    id: uuid.UUID
    code: str
    building_code: str
    floor_label_ar: str
    floor_label_en: str | None
    unit_type: UnitType
    area_m2: Decimal
    bedrooms: int | None
    bathrooms: int | None
    finishing: Finishing
    total_price: Decimal | None


class PortalLeadCreate(BaseModel):
    name: Name
    phone: RawPhone
    email: Email | None = None
    project_id: uuid.UUID | None = None
    unit_types: list[UnitType] = Field(default_factory=list, max_length=5)
    budget_max: Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)] | None = None
    payment_method: PaymentMethod | None = None
    notes: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
        | None
    ) = None


class PortalLeadCreated(BaseModel):
    reference: uuid.UUID
    status: Literal["registered", "taken_over"] = Field(
        description="taken_over: the client was registered by another broker whose "
        "protection had run out; the registration is now yours"
    )
    protected_until: datetime


class PortalContract(BaseModel):
    contract_number: str
    status: ContractStatus
    contract_date: date
    signed_at: datetime | None
    unit_code: str
    net_price: Decimal


class PortalLead(BaseModel):
    id: uuid.UUID
    client_name_ar: str | None
    client_name_en: str | None
    phone_e164: str | None
    project_id: uuid.UUID | None
    project_name_ar: str | None
    project_name_en: str | None
    stage: LeadStage
    registered_at: datetime
    protected_until: datetime
    agent_name_ar: str | None = Field(description="Your agent who registered the client")
    agent_name_en: str | None
    sales_agent_name: str | None = Field(description="Eshbelia's agent handling the client")
    created_at: datetime


class PortalCommission(BaseModel):
    id: uuid.UUID
    lead_id: uuid.UUID
    contract_number: str
    contract_date: date
    client_name_ar: str | None
    client_name_en: str | None
    project_name_ar: str
    project_name_en: str | None
    unit_code: str
    rate_pct: Decimal
    amount: Decimal
    status: CommissionStatus
    eligible_at: datetime | None
    paid_on: date | None
    payment_reference: str | None


class PortalLeadDetail(PortalLead):
    unit_types: list[UnitType]
    budget_max: Decimal | None
    payment_method: PaymentMethod | None
    notes: str | None
    contract: PortalContract | None = None
    commission: PortalCommission | None = None
