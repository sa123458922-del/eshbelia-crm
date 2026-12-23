from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints

from app.core.permissions import Role
from app.core.phone import InvalidPhone, normalize_phone

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
TeamName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
Locale = Literal["ar", "en"]


def _phone(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    try:
        return normalize_phone(value)
    except InvalidPhone as exc:
        msg = "Invalid phone number"
        raise ValueError(msg) from exc


def _lower(value: str) -> str:
    return value.strip().lower()


Phone = Annotated[str | None, AfterValidator(_phone)]
Email = Annotated[EmailStr, AfterValidator(_lower)]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------- users ----------------


class UserSummary(ORMModel):
    id: uuid.UUID
    full_name_ar: str
    full_name_en: str | None
    role: Role


class UserOut(ORMModel):
    id: uuid.UUID
    email: str
    phone_e164: str | None
    full_name_ar: str
    full_name_en: str | None
    role: Role
    team_id: uuid.UUID | None
    broker_agent_id: uuid.UUID | None = Field(None, description="Broker users only")
    accepts_leads: bool
    locale: Locale
    is_active: bool
    must_change_password: bool
    last_login_at: datetime | None
    created_at: datetime
    version: int


class UserCreate(BaseModel):
    email: Email
    full_name_ar: Name
    full_name_en: Name | None = None
    phone: Phone = None
    role: Role
    team_id: uuid.UUID | None = None
    broker_agent_id: uuid.UUID | None = Field(
        None, description="Required for the broker role: the agent this user logs in as"
    )
    accepts_leads: bool = False
    locale: Locale = "ar"
    password: str = Field(min_length=1, max_length=256, description="Temporary password")


class UserUpdate(BaseModel):
    version: int = Field(description="The version you edited (optimistic locking)")
    email: Email | None = None
    full_name_ar: Name | None = None
    full_name_en: Name | None = None
    phone: Phone = None
    role: Role | None = None
    team_id: uuid.UUID | None = None
    broker_agent_id: uuid.UUID | None = None
    accepts_leads: bool | None = None
    locale: Locale | None = None
    is_active: bool | None = None


class PasswordReset(BaseModel):
    password: str = Field(min_length=1, max_length=256)


# ---------------- teams ----------------


class TeamOut(ORMModel):
    id: uuid.UUID
    name_ar: str
    name_en: str | None
    manager: UserSummary | None
    director: UserSummary | None
    is_active: bool
    member_count: int = 0
    version: int


class TeamDetail(TeamOut):
    members: list[UserSummary] = Field(default_factory=list)


class TeamCreate(BaseModel):
    name_ar: TeamName
    name_en: TeamName | None = None
    manager_id: uuid.UUID | None = None
    director_id: uuid.UUID | None = None


class TeamUpdate(BaseModel):
    version: int
    name_ar: TeamName | None = None
    name_en: TeamName | None = None
    manager_id: uuid.UUID | None = None
    director_id: uuid.UUID | None = None
    is_active: bool | None = None
