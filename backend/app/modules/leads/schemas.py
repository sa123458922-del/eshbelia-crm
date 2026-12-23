from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.modules.contacts.schemas import (
    ContactCreate,
    ContactOut,
    Name,
    RawPhone,
)
from app.modules.inventory.models import UnitType
from app.modules.inventory.schemas import Notes
from app.modules.leads.models import LeadSource, LeadStage, PaymentMethod, Temperature
from app.modules.users.schemas import Email

Budget = Annotated[Decimal, Field(ge=0, le=Decimal("999999999999.99"), decimal_places=2)]
ExternalRef = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Bedrooms = Annotated[int, Field(ge=0, le=10)]


class ORMModel(BaseModel):
    model_config = ConfigDict(
        from_attributes=True, json_schema_serialization_defaults_required=True
    )


class InterestFields(BaseModel):
    interest_project_id: uuid.UUID | None = None
    interest_unit_types: list[UnitType] = Field(default_factory=list, max_length=5)
    bedrooms_min: Bedrooms | None = None
    budget_min: Budget | None = None
    budget_max: Budget | None = None
    payment_method: PaymentMethod | None = None
    expected_close_date: date | None = None
    notes: Notes | None = None

    @model_validator(mode="after")
    def _budget(self) -> Self:
        if (
            self.budget_min is not None
            and self.budget_max is not None
            and self.budget_min > self.budget_max
        ):
            msg = "The minimum budget is above the maximum"
            raise ValueError(msg)
        self.interest_unit_types = list(dict.fromkeys(self.interest_unit_types))
        return self


class LeadCreate(InterestFields):
    """A lead for an existing contact (``contact_id``) or a new one (``contact``)."""

    contact_id: uuid.UUID | None = None
    contact: ContactCreate | None = None
    source: LeadSource
    source_meta: dict[str, Any] = Field(default_factory=dict)
    referred_by_contact_id: uuid.UUID | None = None
    broker_company_id: uuid.UUID | None = Field(
        None, description="The broker company that brought the client (source broker)"
    )
    broker_agent_id: uuid.UUID | None = None
    assigned_to_id: uuid.UUID | None = Field(
        None,
        description="Leave empty: agents get the lead themselves, managers route it to "
        "their team, directors and admins use the routing setting",
    )

    @model_validator(mode="after")
    def _one_contact(self) -> Self:
        if (self.contact_id is None) == (self.contact is None):
            msg = "Give either contact_id or contact"
            raise ValueError(msg)
        return self


class LeadUpdate(BaseModel):
    version: int
    interest_project_id: uuid.UUID | None = None
    interest_unit_types: list[UnitType] | None = Field(None, max_length=5)
    bedrooms_min: Bedrooms | None = None
    budget_min: Budget | None = None
    budget_max: Budget | None = None
    payment_method: PaymentMethod | None = None
    expected_close_date: date | None = None
    notes: Notes | None = None
    referred_by_contact_id: uuid.UUID | None = None
    broker_company_id: uuid.UUID | None = Field(
        None, description="Broker leads only; fixed once the commission exists"
    )
    broker_agent_id: uuid.UUID | None = None


class LeadAssign(BaseModel):
    version: int
    assigned_to_id: uuid.UUID | None = Field(
        description="null returns the lead to its team's queue"
    )


class PersonBrief(BaseModel):
    id: uuid.UUID
    full_name_ar: str
    full_name_en: str | None


class TeamBrief(BaseModel):
    id: uuid.UUID
    name_ar: str
    name_en: str | None


class ProjectBrief(BaseModel):
    id: uuid.UUID
    code: str
    name_ar: str
    name_en: str | None


class CompanyBrief(BaseModel):
    id: uuid.UUID
    name_ar: str
    name_en: str | None


class ContactBrief(BaseModel):
    id: uuid.UUID
    full_name_ar: str | None
    full_name_en: str | None


class LeadListItem(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    id: uuid.UUID
    contact_id: uuid.UUID
    contact_name_ar: str | None
    contact_name_en: str | None
    primary_phone: str | None
    source: LeadSource
    stage: LeadStage
    temperature: Temperature
    score: int
    project_id: uuid.UUID | None
    project_name_ar: str | None
    project_name_en: str | None
    assigned_to_id: uuid.UUID | None
    assigned_to_name: str | None
    team_id: uuid.UUID | None
    broker_company_id: uuid.UUID | None = None
    broker_company_name_ar: str | None = None
    broker_company_name_en: str | None = None
    budget_max: Decimal | None
    inquiry_count: int
    last_inquiry_at: datetime
    created_at: datetime
    stage_changed_at: datetime
    last_activity_at: datetime | None
    next_visit_at: datetime | None = Field(description="The scheduled site visit, if any")
    next_task_due_at: datetime | None = Field(description="Earliest open task on the lead")
    version: int = Field(description="For stage changes straight from a list or the board")


class LeadOut(ORMModel):
    id: uuid.UUID
    contact_id: uuid.UUID
    source: LeadSource
    source_meta: dict[str, Any]
    external_ref: str | None
    stage: LeadStage
    stage_changed_at: datetime
    interest_project_id: uuid.UUID | None
    interest_unit_types: list[UnitType]
    bedrooms_min: int | None
    budget_min: Decimal | None
    budget_max: Decimal | None
    payment_method: PaymentMethod | None
    score: int
    score_breakdown: dict[str, int]
    temperature: Temperature
    expected_close_date: date | None
    notes: str | None
    inquiry_count: int
    last_inquiry_at: datetime
    last_activity_at: datetime | None
    lost_reason_id: uuid.UUID | None
    lost_notes: str | None
    assigned_to_id: uuid.UUID | None
    assigned_at: datetime | None
    team_id: uuid.UUID | None
    referred_by_contact_id: uuid.UUID | None
    broker_company_id: uuid.UUID | None
    broker_agent_id: uuid.UUID | None
    broker_registered_at: datetime | None
    created_at: datetime
    version: int


class LostReasonBrief(ORMModel):
    id: uuid.UUID
    name_ar: str
    name_en: str | None


class LeadDetail(LeadOut):
    contact: ContactOut
    project: ProjectBrief | None = None
    assigned_to: PersonBrief | None = None
    team: TeamBrief | None = None
    referred_by: ContactBrief | None = None
    created_by_name: str | None = None
    api_client_name: str | None = None
    lost_reason: LostReasonBrief | None = None
    broker_company: CompanyBrief | None = None
    broker_agent: PersonBrief | None = None
    broker_protected_until: datetime | None = Field(
        None, description="Until when the broker's registration protects this client"
    )


class AssigneeOption(BaseModel):
    id: uuid.UUID
    full_name_ar: str
    full_name_en: str | None
    team_id: uuid.UUID | None
    open_leads: int


# ---------------- public capture ----------------


class CaptureUtm(BaseModel):
    model_config = ConfigDict(extra="ignore")
    source: str | None = Field(None, max_length=120)
    medium: str | None = Field(None, max_length=120)
    campaign: str | None = Field(None, max_length=200)
    content: str | None = Field(None, max_length=200)
    term: str | None = Field(None, max_length=200)


class LeadCapture(BaseModel):
    """What a website form, ad integration or the WhatsApp bot sends."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "محمد أحمد",
                "phone": "01012345678",
                "email": "m.ahmed@example.com",
                "project_code": "ESH-D7",
                "unit_types": ["apartment"],
                "budget_max": 2000000,
                "payment_method": "installments",
                "message": "عايز شقة 3 غرف",
                "external_ref": "form-2026-000123",
                "utm": {"source": "facebook", "campaign": "d7-launch"},
            }
        }
    )

    name: Name
    phone: RawPhone
    email: Email | None = None
    source: LeadSource | None = Field(None, description="Defaults to the API client's source")
    external_ref: ExternalRef | None = Field(
        None, description="Your id for this submission: sending it again changes nothing"
    )
    project_code: str | None = Field(None, max_length=20)
    unit_types: list[UnitType] = Field(default_factory=list, max_length=5)
    bedrooms_min: Bedrooms | None = None
    budget_min: Budget | None = None
    budget_max: Budget | None = None
    payment_method: PaymentMethod | None = None
    preferred_language: Literal["ar", "en"] | None = None
    message: str | None = Field(None, max_length=2000)
    utm: CaptureUtm | None = None
    meta: dict[str, str] = Field(
        default_factory=dict, max_length=20, description="ad_id, form name, event…"
    )

    @model_validator(mode="after")
    def _budget(self) -> Self:
        if (
            self.budget_min is not None
            and self.budget_max is not None
            and self.budget_min > self.budget_max
        ):
            msg = "The minimum budget is above the maximum"
            raise ValueError(msg)
        return self


class CaptureResult(BaseModel):
    reference: uuid.UUID = Field(description="The lead this submission created or updated")
    status: Literal["created", "reinquiry", "duplicate"]


# ---------------- api clients ----------------


class ApiClientOut(ORMModel):
    id: uuid.UUID
    name: str
    key_prefix: str
    scopes: list[str]
    default_source: LeadSource
    signed: bool
    notes: str | None
    last_used_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class ApiClientCreate(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    default_source: LeadSource = LeadSource.WEBSITE
    signed: bool = Field(False, description="Require an HMAC signature on every request")
    notes: Notes | None = None


class ApiClientCreated(BaseModel):
    client: ApiClientOut
    api_key: str = Field(description="Shown once: store it now")
    hmac_secret: str | None = Field(None, description="Shown once, only for signed clients")
