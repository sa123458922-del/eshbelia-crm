from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, EmailStr, Field

from app.core.permissions import DataScope
from app.modules.users.schemas import Locale, Name, Phone, UserOut


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class MeOut(UserOut):
    team_name_ar: str | None = None
    team_name_en: str | None = None
    permissions: list[str]
    data_scope: DataScope


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = Field(description="Seconds until the access token expires")
    user: MeOut


class ProfileUpdate(BaseModel):
    full_name_ar: Name | None = None
    full_name_en: Name | None = None
    phone: Phone = None
    locale: Locale | None = None


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)
