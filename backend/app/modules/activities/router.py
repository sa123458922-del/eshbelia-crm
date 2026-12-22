from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.api.deps import Principal, SessionDep, require
from app.core.errors import Problem
from app.core.pagination import Page, PageParams, page_params
from app.core.permissions import Permission
from app.db.session import committed
from app.modules.activities.models import ActivityType
from app.modules.activities.schemas import (
    ActivityCreate,
    ActivityOut,
    ActivityUpdate,
    TimelineItem,
    TimelineKind,
)
from app.modules.activities.service import ActivityService, TaskStatus

activities_router = APIRouter(tags=["activities"])

_ERRORS: dict[int | str, dict[str, object]] = {
    403: {"model": Problem},
    404: {"model": Problem},
    409: {"model": Problem},
    422: {"model": Problem},
}

CanRead = Annotated[Principal, Depends(require(Permission.LEADS_READ))]
CanReadContacts = Annotated[Principal, Depends(require(Permission.CONTACTS_READ))]
CanLog = Annotated[Principal, Depends(require(Permission.ACTIVITIES_MANAGE))]
Pagination = Annotated[PageParams, Depends(page_params)]


def _activities(session: SessionDep) -> ActivityService:
    return ActivityService(session)


Activities = Annotated[ActivityService, Depends(_activities)]


@activities_router.get("/activities", response_model=Page[ActivityOut], responses=_ERRORS)
async def list_activities(
    principal: CanRead,
    service: Activities,
    pagination: Pagination,
    sort: Annotated[str | None, Query(description="e.g. -occurred_at, due_at")] = None,
    lead_id: uuid.UUID | None = None,
    contact_id: uuid.UUID | None = None,
    type: Annotated[list[ActivityType] | None, Query()] = None,
    assigned_to_id: uuid.UUID | None = None,
    mine: Annotated[bool, Query(description="Tasks assigned to me")] = False,
    task_status: TaskStatus | None = None,
    due_before: datetime | None = None,
) -> Page[ActivityOut]:
    return await service.list(
        principal,
        pagination,
        sort,
        lead_id=lead_id,
        contact_id=contact_id,
        type=type,
        assigned_to_id=assigned_to_id,
        mine=mine,
        task_status=task_status,
        due_before=due_before,
    )


@activities_router.post(
    "/activities", response_model=ActivityOut, status_code=201, responses=_ERRORS
)
async def create_activity(
    body: ActivityCreate, principal: CanLog, service: Activities
) -> ActivityOut:
    activity = await service.create(principal, body)
    return await committed(service.session, await service.get(principal, activity.id))


@activities_router.get("/activities/{activity_id}", response_model=ActivityOut, responses=_ERRORS)
async def get_activity(
    activity_id: uuid.UUID, principal: CanRead, service: Activities
) -> ActivityOut:
    return await service.get(principal, activity_id)


@activities_router.patch("/activities/{activity_id}", response_model=ActivityOut, responses=_ERRORS)
async def update_activity(
    activity_id: uuid.UUID, body: ActivityUpdate, principal: CanLog, service: Activities
) -> ActivityOut:
    await service.update(principal, activity_id, body)
    return await committed(service.session, await service.get(principal, activity_id))


@activities_router.delete("/activities/{activity_id}", status_code=204, responses=_ERRORS)
async def delete_activity(
    activity_id: uuid.UUID,
    principal: CanLog,
    service: Activities,
    version: Annotated[int, Query()],
) -> Response:
    await service.delete(principal, activity_id, version)
    await service.session.commit()
    return Response(status_code=204)


@activities_router.get(
    "/leads/{lead_id}/timeline",
    response_model=Page[TimelineItem],
    responses=_ERRORS,
    summary="Everything that happened on a lead, newest first",
)
async def lead_timeline(
    lead_id: uuid.UUID,
    principal: CanRead,
    service: Activities,
    pagination: Pagination,
    kind: Annotated[list[TimelineKind] | None, Query()] = None,
) -> Page[TimelineItem]:
    return await service.lead_timeline(principal, lead_id, pagination, kind)


@activities_router.get(
    "/contacts/{contact_id}/timeline",
    response_model=Page[TimelineItem],
    responses=_ERRORS,
    summary="Everything that happened with a contact across their leads, newest first",
)
async def contact_timeline(
    contact_id: uuid.UUID,
    principal: CanReadContacts,
    service: Activities,
    pagination: Pagination,
    kind: Annotated[list[TimelineKind] | None, Query()] = None,
) -> Page[TimelineItem]:
    return await service.contact_timeline(principal, contact_id, pagination, kind)
