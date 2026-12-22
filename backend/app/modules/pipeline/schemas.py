from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.modules.leads.models import LeadStage
from app.modules.leads.schemas import LeadListItem, ORMModel
from app.modules.pipeline.models import VisitStatus

ReasonName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
Minutes = Annotated[int, Field(ge=15, le=480)]


# ---------------- lost reasons ----------------


class LostReasonOut(ORMModel):
    id: uuid.UUID
    code: str | None
    name_ar: str
    name_en: str | None
    is_active: bool
    is_system: bool
    sort_order: int
    version: int


class LostReasonCreate(BaseModel):
    name_ar: ReasonName
    name_en: ReasonName | None = None
    sort_order: int = Field(default=100, ge=0, le=999)


class LostReasonUpdate(BaseModel):
    version: int
    name_ar: ReasonName | None = None
    name_en: ReasonName | None = None
    is_active: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=999)


# ---------------- stages & board ----------------


class StageChange(BaseModel):
    """Move a lead to another stage by hand. ``lost`` needs a reason."""

    version: int
    stage: LeadStage
    lost_reason_id: uuid.UUID | None = None
    lost_notes: ShortText | None = None
    note: ShortText | None = Field(None, description="Why, for the lead's timeline")


class BoardColumn(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    stage: LeadStage
    system_managed: bool = Field(description="Set only by sales events: no dropping in or out")
    total: int
    items: list[LeadListItem]


class Board(BaseModel):
    columns: list[BoardColumn]
    closed_within_days: int = Field(description="Won/lost columns show only recent leads")


# ---------------- site visits ----------------


class VisitCreate(BaseModel):
    lead_id: uuid.UUID
    project_id: uuid.UUID | None = Field(None, description="Defaults to the lead's project")
    agent_id: uuid.UUID | None = Field(
        None, description="Who shows the client around; defaults to the lead's owner"
    )
    scheduled_at: datetime
    duration_min: Minutes = 60
    notes: LongText | None = None
    allow_overlap: bool = Field(False, description="Book even if the agent has another visit")


class VisitUpdate(BaseModel):
    """Reschedule or reassign a visit that is still scheduled."""

    version: int
    scheduled_at: datetime | None = None
    duration_min: Minutes | None = None
    agent_id: uuid.UUID | None = None
    notes: LongText | None = None
    allow_overlap: bool = False


class VisitClose(BaseModel):
    version: int
    status: Literal[VisitStatus.COMPLETED, VisitStatus.NO_SHOW, VisitStatus.CANCELLED]
    outcome_notes: LongText | None = None
    cancel_reason: ShortText | None = None

    @model_validator(mode="after")
    def _reason(self) -> Self:
        if self.status is VisitStatus.CANCELLED and not self.cancel_reason:
            msg = "Say why the visit was cancelled"
            raise ValueError(msg)
        return self


class VisitOut(ORMModel):
    id: uuid.UUID
    lead_id: uuid.UUID
    project_id: uuid.UUID
    agent_id: uuid.UUID
    scheduled_at: datetime
    duration_min: int
    status: VisitStatus
    notes: str | None
    outcome_notes: str | None
    cancel_reason: str | None
    closed_at: datetime | None
    reschedule_count: int
    created_at: datetime
    version: int
    # Filled by the service:
    contact_id: uuid.UUID | None = None
    contact_name_ar: str | None = None
    contact_name_en: str | None = None
    contact_phone: str | None = None
    project_name_ar: str | None = None
    project_name_en: str | None = None
    agent_name: str | None = None
