from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.modules.notifications.catalog import Category, EntityType, Kind


class NotificationOut(BaseModel):
    id: uuid.UUID
    kind: Kind
    category: Category
    title: str
    body: str
    link: str = Field(description="App path without the locale prefix, e.g. /contracts/{id}")
    entity_type: EntityType
    entity_id: uuid.UUID
    created_at: datetime
    read_at: datetime | None


class NotificationSummary(BaseModel):
    unread: int


class ReadAllOut(BaseModel):
    marked: int


class PreferenceOut(BaseModel):
    kind: Kind
    category: Category
    label: str
    in_app: bool
    email: bool
    default_email: bool


class PreferenceIn(BaseModel):
    kind: Kind
    in_app: bool
    email: bool


class PreferencesUpdate(BaseModel):
    items: list[PreferenceIn] = Field(min_length=1, max_length=100)
