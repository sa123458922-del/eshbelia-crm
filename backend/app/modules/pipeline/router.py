from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import Principal, SessionDep, require
from app.core.errors import Problem
from app.core.pagination import Page, PageParams, page_params
from app.core.permissions import Permission
from app.db.session import committed
from app.modules.leads.models import LeadSource, Temperature
from app.modules.leads.schemas import LeadDetail
from app.modules.leads.service import LeadService
from app.modules.pipeline.models import VisitStatus
from app.modules.pipeline.schemas import (
    Board,
    LostReasonCreate,
    LostReasonOut,
    LostReasonUpdate,
    StageChange,
    VisitClose,
    VisitCreate,
    VisitOut,
    VisitUpdate,
)
from app.modules.pipeline.service import PipelineService, VisitService

pipeline_router = APIRouter(tags=["pipeline"])
visits_router = APIRouter(prefix="/site-visits", tags=["site-visits"])

_ERRORS: dict[int | str, dict[str, object]] = {
    403: {"model": Problem},
    404: {"model": Problem},
    409: {"model": Problem},
    422: {"model": Problem},
}

CanRead = Annotated[Principal, Depends(require(Permission.LEADS_READ))]
CanManage = Annotated[Principal, Depends(require(Permission.LEADS_MANAGE))]
CanSchedule = Annotated[Principal, Depends(require(Permission.ACTIVITIES_MANAGE))]
CanConfigure = Annotated[Principal, Depends(require(Permission.SETTINGS_MANAGE))]
Pagination = Annotated[PageParams, Depends(page_params)]


def _pipeline(session: SessionDep) -> PipelineService:
    return PipelineService(session)


def _visits(session: SessionDep) -> VisitService:
    return VisitService(session)


Pipeline = Annotated[PipelineService, Depends(_pipeline)]
Visits = Annotated[VisitService, Depends(_visits)]


# ---------------- lost reasons ----------------


@pipeline_router.get("/lost-reasons", response_model=list[LostReasonOut], responses=_ERRORS)
async def list_lost_reasons(
    _: CanRead, service: Pipeline, include_inactive: bool = False
) -> list[LostReasonOut]:
    return [
        LostReasonOut.model_validate(r)
        for r in await service.lost_reasons(include_inactive=include_inactive)
    ]


@pipeline_router.post(
    "/lost-reasons", response_model=LostReasonOut, status_code=201, responses=_ERRORS
)
async def create_lost_reason(
    body: LostReasonCreate, _: CanConfigure, service: Pipeline
) -> LostReasonOut:
    reason = await service.create_reason(body)
    return await committed(service.session, LostReasonOut.model_validate(reason))


@pipeline_router.patch("/lost-reasons/{reason_id}", response_model=LostReasonOut, responses=_ERRORS)
async def update_lost_reason(
    reason_id: uuid.UUID, body: LostReasonUpdate, _: CanConfigure, service: Pipeline
) -> LostReasonOut:
    reason = await service.update_reason(reason_id, body)
    return await committed(service.session, LostReasonOut.model_validate(reason))


# ---------------- stages & board ----------------


@pipeline_router.get(
    "/pipeline/board",
    response_model=Board,
    responses=_ERRORS,
    summary="Leads by stage, for the Kanban board",
)
async def get_board(
    principal: CanRead,
    service: Pipeline,
    per_column: Annotated[int, Query(ge=1, le=100)] = 30,
    closed_within_days: Annotated[int, Query(ge=1, le=365)] = 30,
    sort: Annotated[str | None, Query(description="Card order, e.g. -score")] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    source: Annotated[list[LeadSource] | None, Query()] = None,
    temperature: Annotated[list[Temperature] | None, Query()] = None,
    project_id: uuid.UUID | None = None,
    assigned_to_id: uuid.UUID | None = None,
    unassigned: bool | None = None,
    team_id: uuid.UUID | None = None,
) -> Board:
    return await service.board(
        principal,
        per_column=per_column,
        closed_within_days=closed_within_days,
        sort=sort,
        q=q,
        source=source,
        temperature=temperature,
        project_id=project_id,
        assigned_to_id=assigned_to_id,
        unassigned=unassigned,
        team_id=team_id,
    )


@pipeline_router.patch(
    "/leads/{lead_id}/stage",
    response_model=LeadDetail,
    responses=_ERRORS,
    summary="Move a lead to another stage",
    description="Reservation, contract and won are set by sales events: moving a lead into "
    "or out of them returns 422 STAGE_SYSTEM_MANAGED. `lost` needs `lost_reason_id`.",
)
async def change_stage(
    lead_id: uuid.UUID, body: StageChange, principal: CanManage, service: Pipeline
) -> LeadDetail:
    await service.change_stage(principal, lead_id, body)
    detail = await LeadService(service.session).detail(principal, lead_id)
    return await committed(service.session, detail)


# ---------------- site visits ----------------


@visits_router.get("", response_model=Page[VisitOut], responses=_ERRORS)
async def list_visits(
    principal: CanRead,
    service: Visits,
    pagination: Pagination,
    sort: Annotated[str | None, Query(description="scheduled_at or -scheduled_at")] = None,
    lead_id: uuid.UUID | None = None,
    agent_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    status: Annotated[list[VisitStatus] | None, Query()] = None,
    scheduled_from: datetime | None = None,
    scheduled_to: datetime | None = None,
) -> Page[VisitOut]:
    return await service.list(
        principal,
        pagination,
        sort,
        lead_id=lead_id,
        agent_id=agent_id,
        project_id=project_id,
        status=status,
        scheduled_from=scheduled_from,
        scheduled_to=scheduled_to,
    )


@visits_router.post("", response_model=VisitOut, status_code=201, responses=_ERRORS)
async def create_visit(body: VisitCreate, principal: CanSchedule, service: Visits) -> VisitOut:
    visit = await service.create(principal, body)
    return await committed(service.session, await service.get(principal, visit.id))


@visits_router.get("/{visit_id}", response_model=VisitOut, responses=_ERRORS)
async def get_visit(visit_id: uuid.UUID, principal: CanRead, service: Visits) -> VisitOut:
    return await service.get(principal, visit_id)


@visits_router.patch(
    "/{visit_id}", response_model=VisitOut, responses=_ERRORS, summary="Reschedule a visit"
)
async def update_visit(
    visit_id: uuid.UUID, body: VisitUpdate, principal: CanSchedule, service: Visits
) -> VisitOut:
    await service.update(principal, visit_id, body)
    return await committed(service.session, await service.get(principal, visit_id))


@visits_router.post(
    "/{visit_id}/close",
    response_model=VisitOut,
    responses=_ERRORS,
    summary="Record how a visit went (completed, no-show) or cancel it",
)
async def close_visit(
    visit_id: uuid.UUID, body: VisitClose, principal: CanSchedule, service: Visits
) -> VisitOut:
    await service.close(principal, visit_id, body)
    return await committed(service.session, await service.get(principal, visit_id))
