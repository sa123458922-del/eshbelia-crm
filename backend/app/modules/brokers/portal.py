"""The broker portal (Phase 7): what a broker user sees and does.

A broker user is one agent of one company (``users.broker_agent_id``) and sees only their
company's leads and commissions, plus the projects and available units they can sell.

Registering a client follows lead protection (PLAN.md §2.3, §2.6). The phone's registry
row is locked first, then the client's open leads decide:

- refused, with the same neutral "already registered" whoever holds the client, when an
  open lead is Eshbelia's own, is this company's already, has reached reservation or
  contract, or is another broker's still inside ``broker_protection_days``
- an open lead of another broker whose protection ran out (and with no deal yet) is
  *taken over*: it is credited to this broker from now on, logged on the lead and audited
- otherwise a new broker lead, routed and handed out like any captured lead. A known
  number with nothing blocking simply gets the new lead: the answer looks the same, so it
  never reveals that the client existed.

What the broker typed (name, phone) is kept on the lead and shown back to them, never the
contact's own record, which may hold more than they know.
"""

from __future__ import annotations

import builtins
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.deps import Principal
from app.core.arabic import like_pattern
from app.core.clock import cairo_today, utcnow
from app.core.errors import Conflict, ErrorCode, NotFound, PermissionDenied, ValidationFailed
from app.core.notify import Notice, get_notifier
from app.core.pagination import Page, PageParams, Sorter, make_page, paginate_rows
from app.core.phone import is_egyptian_mobile, normalize_phone
from app.db.audit import record
from app.modules.activities.models import Activity, ActivityType, Direction
from app.modules.audit.models import AuditAction
from app.modules.brokers.models import (
    BrokerAgent,
    BrokerCompany,
    BrokerStatus,
    Commission,
    CommissionStatus,
)
from app.modules.brokers.schemas import (
    PortalCommission,
    PortalCompany,
    PortalContract,
    PortalLead,
    PortalLeadCreate,
    PortalLeadCreated,
    PortalLeadDetail,
    PortalMe,
    PortalProject,
    PortalUnit,
)
from app.modules.brokers.service import BrokerService
from app.modules.contacts.models import Contact, ContactPhone, PhoneKind
from app.modules.contacts.phones import lock_numbers, phone_users
from app.modules.contacts.schemas import ContactFields
from app.modules.contacts.service import ContactService, NewPhone
from app.modules.inventory.models import Building, Floor, Project, Unit, UnitStatus
from app.modules.leads.models import CLOSED_STAGES, Lead, LeadSource, LeadStage
from app.modules.leads.service import LeadService
from app.modules.pipeline.stages import record_creation
from app.modules.sales.models import Contract, ContractStatus
from app.modules.settings.service import SettingsService
from app.modules.users.models import User

_ARABIC = re.compile("[؀-ۿ]")
# A deal is under way: the client is nobody else's to register.
DEAL_STAGES = frozenset({LeadStage.RESERVATION, LeadStage.CONTRACT})

LEAD_SORTER = Sorter(
    {
        "registered_at": Lead.broker_registered_at,
        "created_at": Lead.created_at,
        "stage_changed_at": Lead.stage_changed_at,
    },
    default="-registered_at",
    tiebreaker=Lead.id,
)
COMMISSION_SORTER = Sorter(
    {"created_at": Commission.created_at, "amount": Commission.amount},
    default="-created_at",
    tiebreaker=Commission.id,
)


@dataclass(frozen=True, slots=True)
class BrokerContext:
    principal: Principal
    agent: BrokerAgent
    company: BrokerCompany


async def broker_context(session: AsyncSession, principal: Principal) -> BrokerContext:
    """The caller's agent and company; an inactive agent can't use the portal at all."""
    agent_id = principal.user.broker_agent_id
    agent = (
        await session.scalar(select(BrokerAgent).where(BrokerAgent.id == agent_id))
        if agent_id
        else None
    )
    if agent is None:
        raise PermissionDenied("The broker portal is for broker accounts")
    if not agent.is_active:
        raise PermissionDenied(
            "Your broker account is inactive", code=ErrorCode.BROKER_AGENT_INACTIVE
        )
    company = await session.scalar(
        select(BrokerCompany)
        .where(BrokerCompany.id == agent.broker_company_id)
        .execution_options(include_deleted=True)
    )
    assert company is not None
    return BrokerContext(principal, agent, company)


def _already_registered() -> Conflict:
    # Deliberately says nothing about who has the client, or since when.
    return Conflict("This client is already registered", code=ErrorCode.CLIENT_ALREADY_REGISTERED)


class PortalService:
    def __init__(self, session: AsyncSession, ctx: BrokerContext) -> None:
        self.session = session
        self.ctx = ctx
        self.leads = LeadService(session)
        self.settings = SettingsService(session)

    async def protection(self) -> timedelta:
        days: int = await self.settings.get("broker_protection_days")
        return timedelta(days=days)

    # ---------------- profile ----------------

    async def me(self) -> PortalMe:
        stats = (await BrokerService(self.session).stats([self.ctx.company.id]))[
            self.ctx.company.id
        ]
        company = self.ctx.company
        agent = self.ctx.agent
        return PortalMe(
            agent_id=agent.id,
            full_name_ar=agent.full_name_ar,
            full_name_en=agent.full_name_en,
            phone_e164=agent.phone_e164,
            company=PortalCompany(
                id=company.id,
                name_ar=company.name_ar,
                name_en=company.name_en,
                status=company.status,
                agreement_end=company.agreement_end,
            ),
            protection_days=(await self.protection()).days,
            leads=stats.leads,
            open_leads=stats.open_leads,
            contracts=stats.contracts,
            commissions_due=stats.commissions_due,
            commissions_paid=stats.commissions_paid,
        )

    # ---------------- inventory ----------------

    async def projects(self) -> builtins.list[PortalProject]:
        available = (
            select(func.count(Unit.id), func.min(Unit.total_price))
            .where(
                Unit.project_id == Project.id,
                Unit.status == UnitStatus.AVAILABLE,
                Unit.total_price.is_not(None),
            )
            .correlate(Project)
        )
        count_col = available.with_only_columns(func.count(Unit.id)).scalar_subquery()
        price_col = available.with_only_columns(func.min(Unit.total_price)).scalar_subquery()
        rows = await self.session.execute(
            select(Project, count_col, price_col).order_by(Project.name_ar)
        )
        return [
            PortalProject(
                id=p.id,
                code=p.code,
                name_ar=p.name_ar,
                name_en=p.name_en,
                city=p.city,
                district=p.district,
                expected_delivery_date=p.expected_delivery_date,
                available_units=count or 0,
                price_from=price,
            )
            for p, count, price in rows.all()
        ]

    async def units(self, project_id: uuid.UUID) -> builtins.list[PortalUnit]:
        rows = await self.session.execute(
            select(Unit, Building.code, Floor.label_ar, Floor.label_en)
            .join(Building, Building.id == Unit.building_id)
            .join(Floor, Floor.id == Unit.floor_id)
            .where(
                Unit.project_id == project_id,
                Unit.status == UnitStatus.AVAILABLE,
                Unit.total_price.is_not(None),
            )
            .order_by(Building.code, Floor.level, Unit.code)
        )
        return [
            PortalUnit(
                id=u.id,
                code=u.code,
                building_code=building,
                floor_label_ar=floor_ar,
                floor_label_en=floor_en,
                unit_type=u.unit_type,
                area_m2=u.area_m2,
                bedrooms=u.bedrooms,
                bathrooms=u.bathrooms,
                finishing=u.finishing,
                total_price=u.total_price,
            )
            for u, building, floor_ar, floor_en in rows.all()
        ]

    # ---------------- registering a client ----------------

    def _ensure_can_register(self) -> None:
        company = self.ctx.company
        ended = company.agreement_end is not None and company.agreement_end < cairo_today()
        if company.status is not BrokerStatus.ACTIVE or company.deleted_at is not None or ended:
            raise PermissionDenied(
                "Your company can't register clients right now",
                code=ErrorCode.BROKER_SUSPENDED,
                extra={"reason": "agreement_ended" if ended else "suspended"},
            )

    async def _project(self, project_id: uuid.UUID | None) -> Project | None:
        if project_id is None:
            return None
        project = await self.session.scalar(select(Project).where(Project.id == project_id))
        if project is None:
            raise ValidationFailed(
                "Project not found",
                code=ErrorCode.PROJECT_NOT_FOUND,
                extra={"field": "project_id"},
            )
        return project

    def _submitted(self, data: PortalLeadCreate, number: str) -> dict[str, Any]:
        return {
            "portal": {
                "name": data.name,
                "phone": number,
                "agent_id": str(self.ctx.agent.id),
                "submitted_at": utcnow().isoformat(),
            }
        }

    def _inquiry(self, data: PortalLeadCreate, contact_id: uuid.UUID, **meta: Any) -> Activity:
        return Activity(
            type=ActivityType.INQUIRY,
            direction=Direction.INBOUND,
            body=data.notes,
            occurred_at=utcnow(),
            contact_id=contact_id,
            meta={
                "source": LeadSource.BROKER.value,
                "broker_company_id": str(self.ctx.company.id),
                "broker_agent_id": str(self.ctx.agent.id),
                **meta,
            },
        )

    async def register(self, data: PortalLeadCreate) -> PortalLeadCreated:
        self._ensure_can_register()
        project = await self._project(data.project_id)
        number = normalize_phone(data.phone)
        await lock_numbers(self.session, [number])
        now = utcnow()
        window = await self.protection()
        cutoff = now - window
        contact_ids = list(
            dict.fromkeys(p.contact_id for p in await phone_users(self.session, [number]))
        )
        open_leads: builtins.list[Lead] = []
        if contact_ids:
            open_leads = list(
                (
                    await self.session.scalars(
                        select(Lead)
                        .where(Lead.contact_id.in_(contact_ids), Lead.stage.not_in(CLOSED_STAGES))
                        .order_by(Lead.created_at)
                        .with_for_update()
                        .execution_options(populate_existing=True)
                    )
                ).all()
            )
        for lead in open_leads:
            registered = lead.broker_registered_at
            if (
                lead.broker_company_id is None
                or lead.broker_company_id == self.ctx.company.id
                or lead.stage in DEAL_STAGES
                or (registered is not None and registered > cutoff)
            ):
                raise _already_registered()
        # Every open lead left is another broker's whose protection ran out.
        project_id = project.id if project else None
        lapsed = next((x for x in open_leads if x.interest_project_id == project_id), None)
        if lapsed is not None:
            await self._take_over(lapsed, data, number, now)
            return PortalLeadCreated(
                reference=lapsed.id, status="taken_over", protected_until=now + window
            )
        lead = await self._new_lead(data, number, project, contact_ids, now)
        return PortalLeadCreated(
            reference=lead.id, status="registered", protected_until=now + window
        )

    async def _take_over(
        self, lead: Lead, data: PortalLeadCreate, number: str, now: datetime
    ) -> None:
        before = {
            "broker_company_id": lead.broker_company_id,
            "broker_agent_id": lead.broker_agent_id,
            "broker_registered_at": lead.broker_registered_at,
        }
        lead.broker_company_id = self.ctx.company.id
        lead.broker_agent_id = self.ctx.agent.id
        lead.broker_registered_at = now
        lead.source_meta = {**lead.source_meta, **self._submitted(data, number)}
        lead.inquiry_count += 1
        lead.last_inquiry_at = now
        self.session.add(
            self._inquiry(
                data,
                lead.contact_id,
                broker_takeover={"from_company_id": str(before["broker_company_id"])},
            )
        )
        await self.session.flush()
        self.session.add(
            Activity(
                type=ActivityType.NOTE,
                body="Broker registration moved after the previous broker's protection ended",
                occurred_at=now,
                contact_id=lead.contact_id,
                lead_id=lead.id,
                meta={"system": "broker_takeover"},
            )
        )
        record(
            self.session, AuditAction.STATE_CHANGE, "leads", lead.id,
            before=before,
            after={"broker_company_id": lead.broker_company_id,
                   "broker_agent_id": lead.broker_agent_id, "broker_registered_at": now},
            reason="broker_protection_ended",
        )  # fmt: skip
        await self.leads.rescore(lead)
        await self.session.flush()
        await get_notifier().send(
            Notice(
                "lead.broker_takeover",
                lead.assigned_to_id,
                {"lead_id": str(lead.id), "broker_company_id": str(self.ctx.company.id)},
            )
        )

    async def _new_lead(
        self,
        data: PortalLeadCreate,
        number: str,
        project: Project | None,
        contact_ids: builtins.list[uuid.UUID],
        now: datetime,
    ) -> Lead:
        if len(contact_ids) == 1:
            contact_id = contact_ids[0]
        else:
            is_arabic = _ARABIC.search(data.name) is not None
            kind = (
                PhoneKind.LANDLINE
                if number.startswith("+20") and not is_egyptian_mobile(number)
                else PhoneKind.MOBILE
            )
            contact = await ContactService(self.session).insert(
                ContactFields(
                    full_name_ar=data.name if is_arabic else None,
                    full_name_en=None if is_arabic else data.name,
                    email=data.email,
                    preferred_language="ar" if is_arabic else "en",
                ),
                [NewPhone(number, data.phone, kind, True)],
                needs_review=len(contact_ids) > 1,  # a shared number used by several
            )
            contact_id = contact.id
        team_id, assignee_id = await self.leads.route(project.id if project else None)
        lead = Lead(
            contact_id=contact_id,
            source=LeadSource.BROKER,
            source_meta=self._submitted(data, number),
            broker_company_id=self.ctx.company.id,
            broker_agent_id=self.ctx.agent.id,
            broker_registered_at=now,
            team_id=team_id,
            assigned_to_id=assignee_id,
            assigned_at=now if assignee_id else None,
            stage=LeadStage.NEW,
            stage_changed_at=now,
            last_inquiry_at=now,
            inquiry_count=1,
            interest_project_id=project.id if project else None,
            interest_unit_types=list(dict.fromkeys(data.unit_types)),
            budget_max=data.budget_max,
            payment_method=data.payment_method,
            notes=data.notes,
        )
        await self.leads.rescore(lead)  # before the INSERT: one audit row, not two
        self.session.add(lead)
        await self.session.flush()
        record_creation(self.session, lead, self.ctx.principal.id)
        inquiry = self._inquiry(data, contact_id)
        inquiry.lead_id = lead.id
        self.session.add(inquiry)
        await self.session.flush()
        if assignee_id is not None:
            await get_notifier().send(
                Notice("lead.assigned", assignee_id, {"lead_id": str(lead.id)})
            )
        return lead

    # ---------------- the company's leads ----------------

    def _lead_select(self) -> Select[Any]:
        agent = aliased(BrokerAgent)
        primary_phone = (
            select(ContactPhone.phone_e164)
            .where(ContactPhone.contact_id == Contact.id, ContactPhone.deleted_at.is_(None))
            .order_by(ContactPhone.is_primary.desc(), ContactPhone.created_at)
            .limit(1)
            .correlate(Contact)
            .scalar_subquery()
        )
        return cast(
            Select[Any],
            select(
                Lead,
                Contact.full_name_ar,
                Contact.full_name_en,
                primary_phone,
                Project.name_ar,
                Project.name_en,
                agent.full_name_ar,
                agent.full_name_en,
                User.full_name_ar,
            )
            .join(Contact, Contact.id == Lead.contact_id)
            .outerjoin(Project, Project.id == Lead.interest_project_id)
            .outerjoin(agent, agent.id == Lead.broker_agent_id)
            .outerjoin(User, User.id == Lead.assigned_to_id)
            .where(Lead.broker_company_id == self.ctx.company.id),
        )

    @staticmethod
    def _lead_row(row: Any, window: timedelta) -> PortalLead:
        lead, name_ar, name_en, phone, p_ar, p_en, agent_ar, agent_en, sales = row
        submitted = lead.source_meta.get("portal") or {}
        if submitted.get("name"):
            # Show what the broker gave us, never more of the contact than they know.
            given = submitted["name"]
            name_ar, name_en = (given, None) if _ARABIC.search(given) else (None, given)
            phone = submitted.get("phone") or phone
        return PortalLead(
            id=lead.id,
            client_name_ar=name_ar,
            client_name_en=name_en,
            phone_e164=phone,
            project_id=lead.interest_project_id,
            project_name_ar=p_ar,
            project_name_en=p_en,
            stage=lead.stage,
            registered_at=lead.broker_registered_at,
            protected_until=lead.broker_registered_at + window,
            agent_name_ar=agent_ar,
            agent_name_en=agent_en,
            sales_agent_name=sales,
            created_at=lead.created_at,
        )

    async def list_leads(
        self,
        params: PageParams,
        sort: str | None,
        *,
        q: str | None = None,
        stage: builtins.list[LeadStage] | None = None,
        open_only: bool = False,
    ) -> Page[PortalLead]:
        stmt = self._lead_select()
        if stage:
            stmt = stmt.where(Lead.stage.in_(stage))
        if open_only:
            stmt = stmt.where(Lead.stage.not_in(CLOSED_STAGES))
        if q and q.strip():
            pattern = like_pattern(q.strip())
            stmt = stmt.where(
                or_(
                    Lead.source_meta["portal"]["name"].astext.ilike(pattern, "\\"),
                    Lead.source_meta["portal"]["phone"].astext.ilike(pattern, "\\"),
                    Contact.full_name_ar.ilike(pattern, "\\"),
                    Contact.full_name_en.ilike(pattern, "\\"),
                )
            )
        rows, total = await paginate_rows(self.session, stmt, params, LEAD_SORTER.parse(sort))
        window = await self.protection()
        return make_page([self._lead_row(r, window) for r in rows], total, params)

    async def lead(self, lead_id: uuid.UUID) -> PortalLeadDetail:
        row = (await self.session.execute(self._lead_select().where(Lead.id == lead_id))).first()
        if row is None:
            raise NotFound("Lead not found", code=ErrorCode.LEAD_NOT_FOUND)
        base = self._lead_row(row, await self.protection())
        lead: Lead = row[0]
        contract_row = (
            await self.session.execute(
                select(Contract, Unit.code)
                .join(Unit, Unit.id == Contract.unit_id)
                .where(Contract.lead_id == lead.id, Contract.status != ContractStatus.CANCELLED)
                .order_by(Contract.created_at.desc())
                .limit(1)
            )
        ).first()
        contract = None
        if contract_row is not None:
            c, unit_code = contract_row
            contract = PortalContract(
                contract_number=c.contract_number,
                status=c.status,
                contract_date=c.contract_date,
                signed_at=c.signed_at,
                unit_code=unit_code,
                net_price=c.net_price,
            )
        commissions = await self._commissions(self._commission_select().where(Lead.id == lead.id))
        return PortalLeadDetail(
            **base.model_dump(),
            unit_types=lead.interest_unit_types,
            budget_max=lead.budget_max,
            payment_method=lead.payment_method,
            notes=lead.notes,
            contract=contract,
            commission=commissions[0] if commissions else None,
        )

    # ---------------- commissions ----------------

    def _commission_select(self) -> Select[Any]:
        return cast(
            Select[Any],
            select(
                Commission,
                Lead,
                Contract.contract_number,
                Contract.contract_date,
                Contact.full_name_ar,
                Contact.full_name_en,
                Project.name_ar,
                Project.name_en,
                Unit.code,
            )
            .join(Contract, Contract.id == Commission.contract_id)
            .join(Lead, Lead.id == Contract.lead_id)
            .join(Contact, Contact.id == Contract.contact_id)
            .join(Project, Project.id == Contract.project_id)
            .join(Unit, Unit.id == Contract.unit_id)
            .where(Commission.broker_company_id == self.ctx.company.id),
        )

    @staticmethod
    def _commission_row(row: Any) -> PortalCommission:
        c, lead, number, contract_date, name_ar, name_en, p_ar, p_en, unit_code = row
        given = (lead.source_meta.get("portal") or {}).get("name")
        if given:
            name_ar, name_en = (given, None) if _ARABIC.search(given) else (None, given)
        return PortalCommission(
            id=c.id,
            lead_id=lead.id,
            contract_number=number,
            contract_date=contract_date,
            client_name_ar=name_ar,
            client_name_en=name_en,
            project_name_ar=p_ar,
            project_name_en=p_en,
            unit_code=unit_code,
            rate_pct=c.rate_pct,
            amount=c.amount,
            status=c.status,
            eligible_at=c.eligible_at,
            paid_on=c.paid_on,
            payment_reference=c.payment_reference,
        )

    async def _commissions(self, stmt: Select[Any]) -> builtins.list[PortalCommission]:
        return [self._commission_row(r) for r in (await self.session.execute(stmt)).all()]

    async def list_commissions(
        self,
        params: PageParams,
        sort: str | None,
        *,
        status: builtins.list[CommissionStatus] | None = None,
    ) -> Page[PortalCommission]:
        stmt = self._commission_select()
        if status:
            stmt = stmt.where(Commission.status.in_(status))
        rows, total = await paginate_rows(self.session, stmt, params, COMMISSION_SORTER.parse(sort))
        return make_page([self._commission_row(r) for r in rows], total, params)


__all__ = ["BrokerContext", "PortalService", "broker_context"]
