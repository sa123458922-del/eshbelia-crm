from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.core.phone import InvalidPhone, normalize_phone
from app.modules.contacts.models import PhoneKind
from app.modules.inventory.schemas import NationalId, Notes
from app.modules.leads.models import LeadSource, LeadStage, Temperature
from app.modules.users.schemas import Email

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=300)]
Country = Annotated[
    str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z]{2}$")
]
Language = Literal["ar", "en"]


def _raw_phone(value: str) -> str:
    """Keep what was typed, but only if it normalises to a valid number."""
    try:
        normalize_phone(value)
    except InvalidPhone as exc:
        msg = "Invalid phone number"
        raise ValueError(msg) from exc
    return value.strip()


RawPhone = Annotated[
    str, StringConstraints(min_length=3, max_length=40), AfterValidator(_raw_phone)
]


class ORMModel(BaseModel):
    model_config = ConfigDict(
        from_attributes=True, json_schema_serialization_defaults_required=True
    )


class Versioned(BaseModel):
    version: int = Field(description="The version you edited (optimistic locking)")


# ---------------- phones ----------------


class PhoneIn(BaseModel):
    phone: RawPhone
    kind: PhoneKind = PhoneKind.MOBILE
    is_primary: bool = False

    @property
    def e164(self) -> str:
        return normalize_phone(self.phone)


class PhoneAdd(PhoneIn):
    share_reason: Reason | None = Field(
        None, description="Mark the number as shared if another contact already uses it"
    )


class PhoneUpdate(BaseModel):
    kind: PhoneKind | None = None
    is_primary: Literal[True] | None = Field(None, description="Make this the primary number")


class PhoneOut(ORMModel):
    id: uuid.UUID
    phone_e164: str
    kind: PhoneKind
    is_primary: bool
    is_shared: bool


class PhoneShare(BaseModel):
    phone: RawPhone
    reason: Reason


class PhoneUnshare(BaseModel):
    phone: RawPhone


class PhoneNumberOut(ORMModel):
    phone_e164: str
    is_shared: bool
    shared_reason: str | None
    shared_at: datetime | None
    contact_count: int


# ---------------- duplicates ----------------


class MatchLead(BaseModel):
    id: uuid.UUID
    stage: LeadStage
    project_name: str | None


class DuplicateMatch(BaseModel):
    """A contact that already uses a number. Contacts outside the caller's scope are
    reported without their identity, only whose client they are."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    phone_e164: str
    is_shared: bool
    visible: bool
    contact_id: uuid.UUID | None = None
    full_name_ar: str | None = None
    full_name_en: str | None = None
    owner_name: str | None = None
    open_leads: list[MatchLead] = Field(default_factory=list)


class PhoneCheck(BaseModel):
    phone_e164: str
    matches: list[DuplicateMatch]


# ---------------- contacts ----------------


class ContactFields(BaseModel):
    full_name_ar: Name | None = None
    full_name_en: Name | None = None
    email: Email | None = None
    national_id: NationalId = None
    nationality: Country = "EG"
    city: ShortText | None = None
    occupation: ShortText | None = None
    preferred_language: Language = "ar"
    notes: Notes | None = None


class ContactCreate(ContactFields):
    phones: list[PhoneIn] = Field(min_length=1, max_length=5)
    share_reason: Reason | None = Field(
        None,
        description="Mark numbers already used by other contacts as shared (needs "
        "contacts:share_phone); without it a match returns 409 CONTACT_PHONE_EXISTS",
    )

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not (self.full_name_ar or self.full_name_en):
            msg = "Give the contact's name in Arabic or English"
            raise ValueError(msg)
        numbers = [p.e164 for p in self.phones]
        if len(set(numbers)) != len(numbers):
            msg = "The same number is listed twice"
            raise ValueError(msg)
        if sum(p.is_primary for p in self.phones) > 1:
            msg = "Only one number can be primary"
            raise ValueError(msg)
        return self


class ContactUpdate(Versioned):
    full_name_ar: Name | None = None
    full_name_en: Name | None = None
    email: Email | None = None
    national_id: NationalId = None
    nationality: Country | None = None
    city: ShortText | None = None
    occupation: ShortText | None = None
    preferred_language: Language | None = None
    notes: Notes | None = None
    needs_review: bool | None = None


class ContactOut(ORMModel):
    id: uuid.UUID
    full_name_ar: str | None
    full_name_en: str | None
    email: str | None
    national_id_last4: str | None
    nationality: str
    city: str | None
    occupation: str | None
    preferred_language: Language
    notes: str | None
    needs_review: bool
    phones: list[PhoneOut]
    created_at: datetime
    version: int


class ContactSummary(ORMModel):
    id: uuid.UUID
    full_name_ar: str | None
    full_name_en: str | None
    primary_phone: str | None = None


class ContactLead(BaseModel):
    """A lead as listed on its contact's page."""

    id: uuid.UUID
    source: LeadSource
    stage: LeadStage
    temperature: Temperature
    score: int
    project_name_ar: str | None
    project_name_en: str | None
    assigned_to_name: str | None
    budget_max: Decimal | None
    created_at: datetime


class ContactDetail(ContactOut):
    created_by_name: str | None = None
    leads: list[ContactLead] = Field(default_factory=list)
    hidden_lead_count: int = Field(0, description="Leads on this contact you can't open")


class ContactListItem(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    id: uuid.UUID
    full_name_ar: str | None
    full_name_en: str | None
    email: str | None
    city: str | None
    primary_phone: str | None
    lead_count: int = 0
    open_lead_count: int = 0
    needs_review: bool
    created_at: datetime


class MergeRequest(BaseModel):
    source_contact_id: uuid.UUID = Field(description="Merged away: soft-deleted afterwards")
    source_version: int
    target_version: int


class MergeResult(BaseModel):
    contact: ContactOut
    moved: dict[str, int] = Field(
        description="How many phones, leads, referrals and activities moved"
    )
