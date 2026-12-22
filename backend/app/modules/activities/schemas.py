from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.modules.activities.models import ActivityType, CallOutcome, Direction, Priority
from app.modules.leads.models import LeadStage
from app.modules.leads.schemas import LostReasonBrief, ORMModel
from app.modules.pipeline.schemas import VisitOut

Subject = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
Seconds = Annotated[int, Field(ge=0, le=86_400)]

# Inquiries come only from lead capture.
LoggableType = Literal[
    ActivityType.CALL,
    ActivityType.WHATSAPP,
    ActivityType.MEETING,
    ActivityType.EMAIL,
    ActivityType.NOTE,
    ActivityType.TASK,
]


class ActivityCreate(BaseModel):
    """Log a call, chat, meeting, email or note, or create a follow-up task.

    Attach it to a lead (its contact is filled in) or to a contact directly."""

    type: LoggableType
    lead_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    unit_id: uuid.UUID | None = None
    direction: Direction | None = None
    subject: Subject | None = None
    body: Body | None = None
    call_outcome: CallOutcome | None = None
    duration_sec: Seconds | None = None
    occurred_at: datetime | None = Field(None, description="When it happened; default now")
    # Tasks only:
    due_at: datetime | None = None
    assigned_to_id: uuid.UUID | None = Field(None, description="Task owner; default you")
    priority: Priority = Priority.NORMAL

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if self.lead_id is None and self.contact_id is None:
            msg = "Attach the activity to a lead or a contact"
            raise ValueError(msg)
        if self.call_outcome is not None and self.type is not ActivityType.CALL:
            msg = "Only calls have an outcome"
            raise ValueError(msg)
        if self.type is ActivityType.TASK:
            if self.due_at is None or self.subject is None:
                msg = "A task needs a title and a due time"
                raise ValueError(msg)
        elif self.due_at is not None or self.assigned_to_id is not None:
            msg = "Only tasks have a due time and an owner"
            raise ValueError(msg)
        if self.type is ActivityType.NOTE and self.body is None:
            msg = "Write the note"
            raise ValueError(msg)
        return self


class ActivityUpdate(BaseModel):
    version: int
    subject: Subject | None = None
    body: Body | None = None
    direction: Direction | None = None
    call_outcome: CallOutcome | None = None
    duration_sec: Seconds | None = None
    occurred_at: datetime | None = None
    due_at: datetime | None = None
    assigned_to_id: uuid.UUID | None = None
    priority: Priority | None = None
    completed: bool | None = Field(None, description="Tasks: mark done (true) or reopen")


class ActivityOut(ORMModel):
    id: uuid.UUID
    type: ActivityType
    direction: Direction | None
    subject: str | None
    body: str | None
    call_outcome: CallOutcome | None
    duration_sec: int | None
    occurred_at: datetime
    contact_id: uuid.UUID | None
    lead_id: uuid.UUID | None
    unit_id: uuid.UUID | None
    assigned_to_id: uuid.UUID | None
    due_at: datetime | None
    completed_at: datetime | None
    priority: Priority
    meta: dict[str, Any]
    created_by_id: uuid.UUID | None
    created_at: datetime
    version: int
    # Filled by the service:
    created_by_name: str | None = None
    assigned_to_name: str | None = None
    completed_by_name: str | None = None
    contact_name_ar: str | None = None
    contact_name_en: str | None = None
    unit_code: str | None = None


# ---------------- timeline ----------------

TimelineKind = Literal["activity", "stage", "visit", "change"]


class StageEvent(BaseModel):
    from_stage: LeadStage | None
    to_stage: LeadStage
    seconds_in_prev_stage: int | None
    lost_reason: LostReasonBrief | None
    note: str | None
    is_system: bool


class ChangeEvent(BaseModel):
    """Edits to the lead an agent cares about (owner, interest, budget, notes)."""

    fields: list[str]
    before: dict[str, Any]
    after: dict[str, Any]
    assigned_from_name: str | None = None
    assigned_to_name: str | None = None


class TimelineItem(BaseModel):
    kind: TimelineKind
    id: str
    at: datetime
    lead_id: uuid.UUID | None
    actor_name: str | None
    activity: ActivityOut | None = None
    stage: StageEvent | None = None
    visit: VisitOut | None = None
    change: ChangeEvent | None = None
