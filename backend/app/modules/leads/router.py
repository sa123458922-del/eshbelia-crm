from __future__ import annotations

import time
import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status

from app.api.deps import Principal, SessionDep, require
from app.core.errors import Problem
from app.core.pagination import Page, PageParams, page_params
from app.core.permissions import Permission
from app.core.rate_limit import RateLimiter, apply_headers, client_ip, get_rate_limiter, too_many
from app.db.audit import Actor, set_actor
from app.db.session import committed
from app.modules.integrations.models import ApiClient
from app.modules.integrations.service import (
    SCOPE_CAPTURE,
    ApiClientService,
    authenticate,
    verify_signature,
)
from app.modules.leads.capture import CaptureService
from app.modules.leads.models import LeadSource, LeadStage, Temperature
from app.modules.leads.schemas import (
    ApiClientCreate,
    ApiClientCreated,
    ApiClientOut,
    AssigneeOption,
    CaptureResult,
    LeadAssign,
    LeadCapture,
    LeadCreate,
    LeadDetail,
    LeadListItem,
    LeadUpdate,
)
from app.modules.leads.service import LeadService

leads_router = APIRouter(tags=["leads"])
public_router = APIRouter(prefix="/public", tags=["public"])
api_clients_router = APIRouter(prefix="/api-clients", tags=["api-clients"])

_ERRORS: dict[int | str, dict[str, object]] = {
    403: {"model": Problem},
    404: {"model": Problem},
    409: {"model": Problem},
}

CanRead = Annotated[Principal, Depends(require(Permission.LEADS_READ))]
CanManage = Annotated[Principal, Depends(require(Permission.LEADS_MANAGE))]
CanAssign = Annotated[Principal, Depends(require(Permission.LEADS_MANAGE, Permission.LEADS_ASSIGN))]
CanIntegrate = Annotated[Principal, Depends(require(Permission.INTEGRATIONS_MANAGE))]
Pagination = Annotated[PageParams, Depends(page_params)]

# Per API client; a website form rarely sends more than a few leads a minute.
CAPTURE_PER_MINUTE = 60


def _leads(session: SessionDep) -> LeadService:
    return LeadService(session)


Leads = Annotated[LeadService, Depends(_leads)]


# ---------------- staff ----------------


@leads_router.get("/leads", response_model=Page[LeadListItem], responses=_ERRORS)
async def list_leads(
    principal: CanRead,
    service: Leads,
    pagination: Pagination,
    sort: Annotated[str | None, Query(description="e.g. -score, -last_inquiry_at")] = None,
    q: Annotated[
        str | None, Query(max_length=100, description="Contact name, email or phone")
    ] = None,
    stage: Annotated[list[LeadStage] | None, Query()] = None,
    source: Annotated[list[LeadSource] | None, Query()] = None,
    temperature: Annotated[list[Temperature] | None, Query()] = None,
    project_id: uuid.UUID | None = None,
    assigned_to_id: uuid.UUID | None = None,
    unassigned: bool | None = None,
    team_id: uuid.UUID | None = None,
    broker_company_id: Annotated[
        uuid.UUID | None, Query(description="Leads brought by this broker company")
    ] = None,
    open_only: bool = False,
    created_from: date | None = None,
    created_to: date | None = None,
) -> Page[LeadListItem]:
    return await service.list(
        principal,
        pagination,
        sort,
        q=q,
        stage=stage,
        source=source,
        temperature=temperature,
        project_id=project_id,
        assigned_to_id=assigned_to_id,
        unassigned=unassigned,
        team_id=team_id,
        broker_company_id=broker_company_id,
        open_only=open_only,
        created_from=created_from,
        created_to=created_to,
    )


@leads_router.post(
    "/leads",
    response_model=LeadDetail,
    status_code=201,
    responses=_ERRORS,
    description="With a new contact whose phone is already used, returns 409 "
    "CONTACT_PHONE_EXISTS with `matches`: retry with `contact_id` to attach the lead to "
    "the existing contact, or with `contact.share_reason` to flag the number as shared.",
)
async def create_lead(body: LeadCreate, principal: CanManage, service: Leads) -> LeadDetail:
    lead = await service.create(principal, body)
    return await committed(service.session, await service.detail(principal, lead.id))


@leads_router.get(
    "/leads/assignees",
    response_model=list[AssigneeOption],
    responses=_ERRORS,
    summary="People the caller can assign leads to",
)
async def list_assignees(principal: CanAssign, service: Leads) -> list[AssigneeOption]:
    return await service.assignees(principal)


@leads_router.get("/leads/{lead_id}", response_model=LeadDetail, responses=_ERRORS)
async def get_lead(lead_id: uuid.UUID, principal: CanRead, service: Leads) -> LeadDetail:
    return await service.detail(principal, lead_id)


@leads_router.patch("/leads/{lead_id}", response_model=LeadDetail, responses=_ERRORS)
async def update_lead(
    lead_id: uuid.UUID, body: LeadUpdate, principal: CanManage, service: Leads
) -> LeadDetail:
    await service.update(principal, lead_id, body)
    return await committed(service.session, await service.detail(principal, lead_id))


@leads_router.post("/leads/{lead_id}/assign", response_model=LeadDetail, responses=_ERRORS)
async def assign_lead(
    lead_id: uuid.UUID, body: LeadAssign, principal: CanAssign, service: Leads
) -> LeadDetail:
    await service.assign(principal, lead_id, body)
    return await committed(service.session, await service.detail(principal, lead_id))


# ---------------- public capture ----------------


async def capture_client(
    request: Request,
    response: Response,
    session: SessionDep,
    limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
    timestamp: Annotated[str | None, Header(alias="X-Eshbelia-Timestamp")] = None,
    signature: Annotated[str | None, Header(alias="X-Eshbelia-Signature")] = None,
) -> ApiClient:
    client = await authenticate(session, api_key, SCOPE_CAPTURE)
    verify_signature(client, await request.body(), timestamp, signature, now=time.time())
    result = await limiter.hit(f"capture:{client.id}", limit=CAPTURE_PER_MINUTE, window=60)
    apply_headers(response, result)
    if not result.allowed:
        raise too_many(result)
    set_actor(
        session,
        Actor(
            user_id=None,
            role="api_client",
            ip=client_ip(request),
            user_agent=(request.headers.get("user-agent") or "")[:512] or None,
        ),
    )
    return client


@public_router.post(
    "/leads",
    response_model=CaptureResult,
    responses={
        200: {"model": CaptureResult, "description": "Re-inquiry or repeated submission"},
        401: {"model": Problem},
        422: {"model": Problem},
        429: {"model": Problem},
    },
    status_code=201,
    summary="Submit a lead (website forms, ads, WhatsApp bot)",
    description="Authenticate with `X-API-Key`. Signed clients also send "
    "`X-Eshbelia-Timestamp` and `X-Eshbelia-Signature: sha256=<HMAC of "
    '"<timestamp>." + body>`. Sending the same `external_ref` again is safe.',
)
async def capture_lead(
    body: LeadCapture,
    response: Response,
    session: SessionDep,
    client: Annotated[ApiClient, Depends(capture_client)],
) -> CaptureResult:
    result = await CaptureService(session).capture(client, body)
    if result.status != "created":
        response.status_code = status.HTTP_200_OK
    return await committed(session, result)


# ---------------- api clients ----------------


def _clients(session: SessionDep) -> ApiClientService:
    return ApiClientService(session)


Clients = Annotated[ApiClientService, Depends(_clients)]


@api_clients_router.get("", response_model=list[ApiClientOut], responses=_ERRORS)
async def list_api_clients(_: CanIntegrate, service: Clients) -> list[ApiClientOut]:
    return await service.list()


@api_clients_router.post("", response_model=ApiClientCreated, status_code=201, responses=_ERRORS)
async def create_api_client(
    body: ApiClientCreate, _: CanIntegrate, service: Clients
) -> ApiClientCreated:
    return await committed(service.session, await service.create(body))


@api_clients_router.post("/{client_id}/revoke", response_model=ApiClientOut, responses=_ERRORS)
async def revoke_api_client(
    client_id: uuid.UUID, _: CanIntegrate, service: Clients
) -> ApiClientOut:
    return await committed(service.session, await service.revoke(client_id))


@api_clients_router.delete(
    "/{client_id}",
    responses=_ERRORS,
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_api_client(
    client_id: uuid.UUID, principal: CanIntegrate, service: Clients
) -> None:
    await service.delete(client_id, principal.id)
    await committed(service.session, None)
