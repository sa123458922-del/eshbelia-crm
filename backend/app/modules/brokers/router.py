from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import Principal, SessionDep, require
from app.core.errors import Problem
from app.core.pagination import Page, PageParams, page_params
from app.core.permissions import Permission
from app.db.session import committed
from app.modules.brokers.models import BrokerStatus, CommissionStatus
from app.modules.brokers.portal import BrokerContext, PortalService, broker_context
from app.modules.brokers.schemas import (
    AgentCreate,
    AgentOut,
    AgentUpdate,
    CommissionAdjust,
    CommissionApprove,
    CommissionCancel,
    CommissionClawback,
    CommissionOut,
    CommissionPay,
    CommissionTotals,
    CompanyCreate,
    CompanyDetail,
    CompanyOption,
    CompanyOut,
    CompanyUpdate,
    PortalCommission,
    PortalLead,
    PortalLeadCreate,
    PortalLeadCreated,
    PortalLeadDetail,
    PortalMe,
    PortalProject,
    PortalUnit,
    RuleCreate,
    RuleOut,
    RuleUpdate,
)
from app.modules.brokers.service import BrokerService, CommissionService, RuleService
from app.modules.leads.models import LeadStage

companies_router = APIRouter(prefix="/broker-companies", tags=["brokers"])
agents_router = APIRouter(prefix="/broker-agents", tags=["brokers"])
rules_router = APIRouter(prefix="/commission-rules", tags=["commissions"])
commissions_router = APIRouter(prefix="/commissions", tags=["commissions"])
contract_commission_router = APIRouter(prefix="/contracts", tags=["commissions"])
portal_router = APIRouter(prefix="/portal", tags=["broker portal"])

_ERRORS: dict[int | str, dict[str, object]] = {
    403: {"model": Problem},
    404: {"model": Problem},
    409: {"model": Problem},
    422: {"model": Problem},
}

CanRead = Annotated[Principal, Depends(require(Permission.BROKERS_READ))]
CanManage = Annotated[Principal, Depends(require(Permission.BROKERS_MANAGE))]
CanManageCommissions = Annotated[Principal, Depends(require(Permission.COMMISSIONS_MANAGE))]
CanUsePortal = Annotated[Principal, Depends(require(Permission.BROKER_PORTAL))]
Pagination = Annotated[PageParams, Depends(page_params)]


def _brokers(session: SessionDep) -> BrokerService:
    return BrokerService(session)


def _rules(session: SessionDep) -> RuleService:
    return RuleService(session)


def _commissions(session: SessionDep) -> CommissionService:
    return CommissionService(session)


async def _portal(session: SessionDep, principal: CanUsePortal) -> PortalService:
    ctx: BrokerContext = await broker_context(session, principal)
    return PortalService(session, ctx)


Brokers = Annotated[BrokerService, Depends(_brokers)]
Rules = Annotated[RuleService, Depends(_rules)]
Commissions = Annotated[CommissionService, Depends(_commissions)]
Portal = Annotated[PortalService, Depends(_portal)]


# ================= companies & agents =================


@companies_router.get("", response_model=Page[CompanyOut], summary="List broker companies")
async def list_companies(
    _: CanRead,
    service: Brokers,
    pagination: Pagination,
    q: Annotated[
        str | None, Query(description="Company name, register number, phone or agent")
    ] = None,
    status_: Annotated[BrokerStatus | None, Query(alias="status")] = None,
    sort: Annotated[str | None, Query(description="name, created_at, agreement_end")] = None,
) -> Page[CompanyOut]:
    return await service.list_companies(pagination, sort, q=q, status=status_)


@companies_router.get(
    "/options",
    response_model=list[CompanyOption],
    summary="Active companies and their active agents",
    description="For the broker pickers on leads and commission rules.",
)
async def company_options(_: CanRead, service: Brokers) -> list[CompanyOption]:
    return await service.options()


@companies_router.get(
    "/{company_id}", response_model=CompanyDetail, responses=_ERRORS, summary="Get a company"
)
async def get_company(company_id: uuid.UUID, _: CanRead, service: Brokers) -> CompanyDetail:
    return await service.company_detail(company_id)


@companies_router.post(
    "",
    response_model=CompanyDetail,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
    summary="Add a broker company",
)
async def create_company(body: CompanyCreate, _: CanManage, service: Brokers) -> CompanyDetail:
    company = await service.create_company(body)
    out = await service.company_detail(company.id)
    return await committed(service.session, out)


@companies_router.patch(
    "/{company_id}",
    response_model=CompanyDetail,
    responses=_ERRORS,
    summary="Change a company",
    description="Suspending a company stops its brokers registering clients; what they "
    "already registered stays theirs.",
)
async def update_company(
    company_id: uuid.UUID, body: CompanyUpdate, _: CanManage, service: Brokers
) -> CompanyDetail:
    await service.update_company(company_id, body)
    out = await service.company_detail(company_id)
    return await committed(service.session, out)


@companies_router.delete(
    "/{company_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_ERRORS,
    summary="Delete a company nothing uses yet",
)
async def delete_company(
    company_id: uuid.UUID,
    principal: CanManage,
    service: Brokers,
    version: Annotated[int, Query()],
) -> Response:
    await service.delete_company(company_id, version, principal.id)
    await service.session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@companies_router.post(
    "/{company_id}/agents",
    response_model=AgentOut,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
    summary="Add an agent to a company",
    description="To let the agent use the broker portal, create a user with the broker role "
    "for them (Users page).",
)
async def add_agent(
    company_id: uuid.UUID, body: AgentCreate, _: CanManage, service: Brokers
) -> AgentOut:
    agent = await service.add_agent(company_id, body)
    out = await service.agent_out(agent)
    return await committed(service.session, out)


@agents_router.patch(
    "/{agent_id}", response_model=AgentOut, responses=_ERRORS, summary="Change an agent"
)
async def update_agent(
    agent_id: uuid.UUID, body: AgentUpdate, _: CanManage, service: Brokers
) -> AgentOut:
    agent = await service.update_agent(agent_id, body)
    out = await service.agent_out(agent)
    return await committed(service.session, out)


@agents_router.delete(
    "/{agent_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_ERRORS,
    summary="Delete an agent nothing uses yet",
)
async def delete_agent(
    agent_id: uuid.UUID,
    principal: CanManage,
    service: Brokers,
    version: Annotated[int, Query()],
) -> Response:
    await service.delete_agent(agent_id, version, principal.id)
    await service.session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ================= commission rules =================


@rules_router.get("", response_model=Page[RuleOut], summary="List commission rules")
async def list_rules(
    _: CanRead,
    service: Rules,
    pagination: Pagination,
    project_id: uuid.UUID | None = None,
    broker_company_id: uuid.UUID | None = None,
    in_effect: Annotated[bool | None, Query(description="Valid today")] = None,
    sort: Annotated[str | None, Query(description="effective_from, rate_pct, created_at")] = None,
) -> Page[RuleOut]:
    return await service.list(
        pagination,
        sort,
        project_id=project_id,
        broker_company_id=broker_company_id,
        in_effect=in_effect,
    )


@rules_router.get(
    "/{rule_id}", response_model=RuleOut, responses=_ERRORS, summary="Get a commission rule"
)
async def get_rule(rule_id: uuid.UUID, _: CanRead, service: Rules) -> RuleOut:
    return await service.detail(rule_id)


@rules_router.post(
    "",
    response_model=RuleOut,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
    summary="Add a commission rule",
    description="Empty project, company or unit type means all. At signing the most specific "
    "rule valid on the contract date wins: company, then project, then unit type. Rules with "
    "the same scope can't overlap in time.",
)
async def create_rule(body: RuleCreate, _: CanManage, service: Rules) -> RuleOut:
    rule = await service.create(body)
    out = await service.detail(rule.id)
    return await committed(service.session, out)


@rules_router.patch(
    "/{rule_id}",
    response_model=RuleOut,
    responses=_ERRORS,
    summary="Change a commission rule",
    description="Commissions already made keep their own rate.",
)
async def update_rule(
    rule_id: uuid.UUID, body: RuleUpdate, _: CanManage, service: Rules
) -> RuleOut:
    await service.update(rule_id, body)
    out = await service.detail(rule_id)
    return await committed(service.session, out)


@rules_router.delete(
    "/{rule_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_ERRORS,
    summary="Delete a commission rule",
)
async def delete_rule(
    rule_id: uuid.UUID,
    principal: CanManage,
    service: Rules,
    version: Annotated[int, Query()],
) -> Response:
    await service.delete(rule_id, version, principal.id)
    await service.session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ================= commissions =================

StatusFilter = Annotated[list[CommissionStatus] | None, Query(alias="status")]


@commissions_router.get(
    "",
    response_model=Page[CommissionOut],
    summary="List commissions",
    description="Follows the contracts' data scope.",
)
async def list_commissions(
    principal: CanRead,
    service: Commissions,
    pagination: Pagination,
    status_: StatusFilter = None,
    broker_company_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    q: Annotated[str | None, Query(description="Contract number, client or company")] = None,
    sort: Annotated[
        str | None, Query(description="created_at, amount, eligible_at, paid_on, contract_date")
    ] = None,
) -> Page[CommissionOut]:
    return await service.list(
        principal,
        pagination,
        sort,
        status=status_,
        broker_company_id=broker_company_id,
        project_id=project_id,
        q=q,
    )


@commissions_router.get(
    "/summary",
    response_model=list[CommissionTotals],
    summary="Count and amount per status",
    description="Same filters as the list, except status.",
)
async def commissions_summary(
    principal: CanRead,
    service: Commissions,
    broker_company_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    q: str | None = None,
) -> list[CommissionTotals]:
    return await service.totals(
        principal, broker_company_id=broker_company_id, project_id=project_id, q=q
    )


@commissions_router.get(
    "/{commission_id}", response_model=CommissionOut, responses=_ERRORS, summary="Get one"
)
async def get_commission(
    commission_id: uuid.UUID, principal: CanRead, service: Commissions
) -> CommissionOut:
    return await service.detail(principal, commission_id)


async def _after(service: Commissions, principal: Principal, cid: uuid.UUID) -> CommissionOut:
    out = await service.detail(principal, cid)
    return await committed(service.session, out)


@commissions_router.post(
    "/{commission_id}/approve",
    response_model=CommissionOut,
    responses=_ERRORS,
    summary="Approve an eligible commission",
)
async def approve_commission(
    commission_id: uuid.UUID,
    body: CommissionApprove,
    principal: CanManageCommissions,
    service: Commissions,
) -> CommissionOut:
    await service.approve(principal, commission_id, body)
    return await _after(service, principal, commission_id)


@commissions_router.post(
    "/{commission_id}/pay",
    response_model=CommissionOut,
    responses=_ERRORS,
    summary="Record that an approved commission was paid",
)
async def pay_commission(
    commission_id: uuid.UUID,
    body: CommissionPay,
    principal: CanManageCommissions,
    service: Commissions,
) -> CommissionOut:
    await service.pay(principal, commission_id, body)
    return await _after(service, principal, commission_id)


@commissions_router.post(
    "/{commission_id}/clawback",
    response_model=CommissionOut,
    responses=_ERRORS,
    summary="Record that the broker paid back a clawed-back commission",
    description="Only for `clawback_due`: the contract was cancelled after the payout.",
)
async def clawback_commission(
    commission_id: uuid.UUID,
    body: CommissionClawback,
    principal: CanManageCommissions,
    service: Commissions,
) -> CommissionOut:
    await service.clawback(principal, commission_id, body)
    return await _after(service, principal, commission_id)


@commissions_router.post(
    "/{commission_id}/cancel",
    response_model=CommissionOut,
    responses=_ERRORS,
    summary="Cancel a commission that isn't paid",
)
async def cancel_commission(
    commission_id: uuid.UUID,
    body: CommissionCancel,
    principal: CanManageCommissions,
    service: Commissions,
) -> CommissionOut:
    await service.cancel(principal, commission_id, body)
    return await _after(service, principal, commission_id)


@commissions_router.post(
    "/{commission_id}/adjust",
    response_model=CommissionOut,
    responses=_ERRORS,
    summary="Set the rate before approval",
    description="For a contract no rule matched (made at 0%) or a negotiated rate.",
)
async def adjust_commission(
    commission_id: uuid.UUID,
    body: CommissionAdjust,
    principal: CanManageCommissions,
    service: Commissions,
) -> CommissionOut:
    await service.adjust(principal, commission_id, body)
    return await _after(service, principal, commission_id)


@contract_commission_router.get(
    "/{contract_id}/commission",
    response_model=CommissionOut | None,
    summary="The broker commission of a contract, if any",
)
async def contract_commission(
    contract_id: uuid.UUID, principal: CanRead, service: Commissions
) -> CommissionOut | None:
    return await service.for_contract(principal, contract_id)


# ================= broker portal =================


@portal_router.get("/me", response_model=PortalMe, responses=_ERRORS, summary="My company")
async def portal_me(service: Portal) -> PortalMe:
    return await service.me()


@portal_router.get(
    "/projects", response_model=list[PortalProject], summary="Projects and what is available"
)
async def portal_projects(service: Portal) -> list[PortalProject]:
    return await service.projects()


@portal_router.get(
    "/projects/{project_id}/units",
    response_model=list[PortalUnit],
    summary="Available units of a project, with prices",
)
async def portal_units(project_id: uuid.UUID, service: Portal) -> list[PortalUnit]:
    return await service.units(project_id)


@portal_router.get("/leads", response_model=Page[PortalLead], summary="My company's clients")
async def portal_leads(
    service: Portal,
    pagination: Pagination,
    q: str | None = None,
    stage: Annotated[list[LeadStage] | None, Query()] = None,
    open_only: bool = False,
    sort: Annotated[
        str | None, Query(description="registered_at, created_at, stage_changed_at")
    ] = None,
) -> Page[PortalLead]:
    return await service.list_leads(pagination, sort, q=q, stage=stage, open_only=open_only)


@portal_router.post(
    "/leads",
    response_model=PortalLeadCreated,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
    summary="Register a client",
    description="Refused with 409 CLIENT_ALREADY_REGISTERED when the client is already "
    "Eshbelia's or another broker's (the answer never says whose). A registration protects "
    "the client for `broker_protection_days`.",
)
async def portal_register(body: PortalLeadCreate, service: Portal) -> PortalLeadCreated:
    out = await service.register(body)
    return await committed(service.session, out)


@portal_router.get(
    "/leads/{lead_id}", response_model=PortalLeadDetail, responses=_ERRORS, summary="One client"
)
async def portal_lead(lead_id: uuid.UUID, service: Portal) -> PortalLeadDetail:
    return await service.lead(lead_id)


@portal_router.get(
    "/commissions", response_model=Page[PortalCommission], summary="My company's commissions"
)
async def portal_commissions(
    service: Portal,
    pagination: Pagination,
    status_: StatusFilter = None,
    sort: Annotated[str | None, Query(description="created_at, amount")] = None,
) -> Page[PortalCommission]:
    return await service.list_commissions(pagination, sort, status=status_)
