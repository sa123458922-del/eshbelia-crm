"""Leads: create (with a new or existing contact), route, score, assign, list, detail.

Rules:
- one *open* lead per contact and project: a second inquiry is a re-inquiry on it
  (``OPEN_LEAD_EXISTS`` for staff, re-inquiry for the capture API)
- who gets a new lead: an agent keeps what they create; a manager's go to their team; a
  director's or admin's follow the ``lead_routing`` setting. Within a team, round-robin
  hands them out unless routing turns ``auto_assign`` off (the lead then waits in the
  team's queue)
- a manager assigns only within their team; directors and admins to any sales user
- the score is recomputed whenever the inputs change (``lead_scoring`` setting)
- stages change only through the pipeline (``app.modules.pipeline.stages``): by hand on the
  board, or by sales events
- a broker credit (company, optionally agent) needs the broker source and an active company;
  it is fixed once the contract's commission exists (``BROKER_LOCKED``). Setting or changing
  the company restarts the broker's protection window
"""

from __future__ import annotations

import builtins
import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.deps import Principal
from app.core.clock import utcnow
from app.core.editing import apply_fields, check_version, updated_fields
from app.core.errors import Conflict, ErrorCode, NotFound, PermissionDenied, ValidationFailed
from app.core.pagination import Page, PageParams, Sorter, make_page, paginate_rows
from app.core.permissions import SALES_ROLES, DataScope, Permission
from app.modules.activities.models import Activity, ActivityType
from app.modules.brokers.models import BrokerAgent, BrokerCompany, Commission
from app.modules.brokers.service import BrokerService
from app.modules.contacts.models import Contact, ContactPhone
from app.modules.contacts.service import ContactService, contact_search
from app.modules.integrations.models import ApiClient
from app.modules.inventory.models import Project, Unit, UnitStatus
from app.modules.leads.assignment import next_assignee
from app.modules.leads.models import CLOSED_STAGES, Lead, LeadSource, LeadStage, Temperature
from app.modules.leads.schemas import (
    AssigneeOption,
    CompanyBrief,
    ContactBrief,
    LeadAssign,
    LeadCreate,
    LeadDetail,
    LeadListItem,
    LeadOut,
    LeadUpdate,
    LostReasonBrief,
    PersonBrief,
    ProjectBrief,
    TeamBrief,
)
from app.modules.leads.scope import lead_clause, scoped
from app.modules.leads.scoring import ScoreInput, score_lead
from app.modules.notifications.catalog import Kind
from app.modules.notifications.events import about_lead
from app.modules.pipeline.models import LostReason, SiteVisit, VisitStatus
from app.modules.pipeline.stages import record_creation
from app.modules.sales.models import Contract
from app.modules.settings.registry import LeadRouting, LeadScoring
from app.modules.settings.service import SettingsService
from app.modules.users.models import Team, User

LEAD_SORTER = Sorter(
    {
        "created_at": Lead.created_at,
        "score": Lead.score,
        "last_inquiry_at": Lead.last_inquiry_at,
        "stage_changed_at": Lead.stage_changed_at,
        "budget_max": Lead.budget_max,
        "last_activity_at": Lead.last_activity_at,
    },
    default="-created_at",
    tiebreaker=Lead.id,
)

# Changing any of these moves the score.
SCORING_FIELDS = frozenset(
    {"interest_project_id", "interest_unit_types", "budget_max", "payment_method"}
)


def _not_found() -> NotFound:
    return NotFound("Lead not found", code=ErrorCode.LEAD_NOT_FOUND)


def _assignee_invalid(detail: str) -> ValidationFailed:
    return ValidationFailed(
        detail, code=ErrorCode.ASSIGNEE_INVALID, extra={"field": "assigned_to_id"}
    )


class LeadService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.contacts = ContactService(session)

    # ---------------- settings & lookups ----------------

    async def scoring_rules(self) -> LeadScoring:
        rules: LeadScoring = await SettingsService(self.session).get("lead_scoring")
        return rules

    async def routing(self) -> LeadRouting:
        routing: LeadRouting = await SettingsService(self.session).get("lead_routing")
        return routing

    async def _project(self, project_id: uuid.UUID | None) -> Project | None:
        if project_id is None:
            return None
        project = await self.session.scalar(select(Project).where(Project.id == project_id))
        if project is None:
            raise ValidationFailed(
                "Project not found",
                code=ErrorCode.PROJECT_NOT_FOUND,
                extra={"field": "interest_project_id"},
            )
        return project

    async def project_min_price(self, project_id: uuid.UUID | None) -> Decimal | None:
        if project_id is None:
            return None
        price: Decimal | None = await self.session.scalar(
            select(func.min(Unit.total_price)).where(
                Unit.project_id == project_id, Unit.status == UnitStatus.AVAILABLE
            )
        )
        return price

    async def rescore(self, lead: Lead, *, rules: LeadScoring | None = None) -> None:
        rules = rules or await self.scoring_rules()
        email = await self.session.scalar(
            select(Contact.email).where(Contact.id == lead.contact_id)
        )
        result = score_lead(
            ScoreInput(
                source=lead.source,
                has_project=lead.interest_project_id is not None,
                has_unit_types=bool(lead.interest_unit_types),
                budget_max=lead.budget_max,
                project_min_price=await self.project_min_price(lead.interest_project_id),
                payment_method=lead.payment_method,
                has_email=email is not None,
                inquiry_count=lead.inquiry_count,
            ),
            rules,
        )
        lead.score = result.total
        lead.score_breakdown = result.breakdown
        lead.temperature = result.temperature

    # ---------------- assignment ----------------

    async def assignable(self, principal: Principal, user_id: uuid.UUID) -> User:
        user = await self.session.scalar(select(User).where(User.id == user_id))
        if user is None or not user.is_active or user.role not in SALES_ROLES:
            raise _assignee_invalid("Choose an active member of the sales team")
        if (
            principal.scope is not DataScope.ALL
            and user.id != principal.id
            and (principal.user.team_id is None or user.team_id != principal.user.team_id)
        ):
            raise _assignee_invalid("You can assign leads only within your team")
        return user

    async def route(
        self, project_id: uuid.UUID | None, *, team_id: uuid.UUID | None = None
    ) -> tuple[uuid.UUID | None, uuid.UUID | None]:
        """(team, assignee) for a lead nobody picked an owner for."""
        routing = await self.routing()
        team = team_id or routing.team_for(project_id)
        if team is None:
            return None, None
        exists_ = await self.session.scalar(
            select(Team.id).where(Team.id == team, Team.is_active.is_(True))
        )
        if exists_ is None:
            return None, None
        assignee = await next_assignee(self.session, team) if routing.auto_assign else None
        return team, assignee

    async def _owner_for_new_lead(
        self, principal: Principal, data: LeadCreate
    ) -> tuple[uuid.UUID | None, uuid.UUID | None]:
        if data.assigned_to_id is not None:
            if data.assigned_to_id != principal.id and not principal.can(Permission.LEADS_ASSIGN):
                raise PermissionDenied(
                    "Only a sales manager can give a lead to someone else",
                    extra={"required": [Permission.LEADS_ASSIGN.value]},
                )
            user = await self.assignable(principal, data.assigned_to_id)
            return user.team_id, user.id
        if not principal.can(Permission.LEADS_ASSIGN):
            return principal.user.team_id, principal.id
        if principal.scope is DataScope.TEAM and principal.user.team_id is not None:
            return await self.route(data.interest_project_id, team_id=principal.user.team_id)
        return await self.route(data.interest_project_id)

    # ---------------- broker credit ----------------

    async def _check_broker(
        self, source: LeadSource, company_id: uuid.UUID | None, agent_id: uuid.UUID | None
    ) -> None:
        if company_id is None and agent_id is None:
            return
        if source is not LeadSource.BROKER:
            raise ValidationFailed(
                "Only a lead from a broker can be credited to one",
                code=ErrorCode.BROKER_SOURCE_REQUIRED,
                extra={"field": "broker_company_id"},
            )
        await BrokerService(self.session).attribution(company_id, agent_id)

    async def _set_broker(self, lead: Lead, data: LeadUpdate, fields: set[str]) -> None:
        company_id = (
            data.broker_company_id if "broker_company_id" in fields else (lead.broker_company_id)
        )
        agent_id = data.broker_agent_id if "broker_agent_id" in fields else lead.broker_agent_id
        if company_id != lead.broker_company_id and "broker_agent_id" not in fields:
            agent_id = None  # a new company: the old company's agent can't stay
        if company_id == lead.broker_company_id and agent_id == lead.broker_agent_id:
            return
        locked = await self.session.scalar(
            select(Commission.id)
            .join(Contract, Contract.id == Commission.contract_id)
            .where(Contract.lead_id == lead.id)
            .limit(1)
        )
        if locked is not None:
            raise Conflict(
                "The broker can't change once the contract's commission exists",
                code=ErrorCode.BROKER_LOCKED,
            )
        await self._check_broker(lead.source, company_id, agent_id)
        if company_id != lead.broker_company_id:
            lead.broker_registered_at = utcnow() if company_id is not None else None
        lead.broker_company_id = company_id
        lead.broker_agent_id = agent_id

    # ---------------- reading ----------------

    async def visible(
        self, principal: Principal, lead_id: uuid.UUID, *, lock: bool = False
    ) -> Lead:
        stmt = scoped(select(Lead).where(Lead.id == lead_id), lead_clause(principal))
        if lock:
            stmt = stmt.with_for_update(of=Lead).execution_options(populate_existing=True)
        lead: Lead | None = await self.session.scalar(stmt)
        if lead is None:
            raise _not_found()
        return lead

    async def open_lead(
        self, contact_id: uuid.UUID, project_id: uuid.UUID | None, *, lock: bool = False
    ) -> Lead | None:
        stmt = (
            select(Lead)
            .where(
                Lead.contact_id == contact_id,
                Lead.stage.not_in(CLOSED_STAGES),
                Lead.interest_project_id.is_(None)
                if project_id is None
                else Lead.interest_project_id == project_id,
            )
            .order_by(Lead.created_at.desc())
            .limit(1)
        )
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        lead: Lead | None = await self.session.scalar(stmt)
        return lead

    async def detail(self, principal: Principal, lead_id: uuid.UUID) -> LeadDetail:
        lead = await self.visible(principal, lead_id)
        contact = await self.session.scalar(
            select(Contact)
            .where(Contact.id == lead.contact_id)
            .execution_options(include_deleted=True)
        )
        if contact is None:  # pragma: no cover - FK guarantees it
            raise _not_found()
        project = await self.session.scalar(
            select(Project)
            .where(Project.id == lead.interest_project_id)
            .execution_options(include_deleted=True)
        )
        assignee = (
            await self.session.get(User, lead.assigned_to_id) if lead.assigned_to_id else None
        )
        team = await self.session.get(Team, lead.team_id) if lead.team_id else None
        referrer = (
            await self.session.get(Contact, lead.referred_by_contact_id)
            if lead.referred_by_contact_id
            else None
        )
        creator = (
            await self.session.scalar(
                select(User.full_name_ar).where(User.id == lead.created_by_id)
            )
            if lead.created_by_id
            else None
        )
        client = (
            await self.session.scalar(
                select(ApiClient.name)
                .where(ApiClient.id == lead.api_client_id)
                .execution_options(include_deleted=True)
            )
            if lead.api_client_id
            else None
        )
        reason = (
            await self.session.scalar(
                select(LostReason)
                .where(LostReason.id == lead.lost_reason_id)
                .execution_options(include_deleted=True)
            )
            if lead.lost_reason_id
            else None
        )
        company = (
            await self.session.scalar(
                select(BrokerCompany)
                .where(BrokerCompany.id == lead.broker_company_id)
                .execution_options(include_deleted=True)
            )
            if lead.broker_company_id
            else None
        )
        broker_agent = (
            await self.session.scalar(
                select(BrokerAgent)
                .where(BrokerAgent.id == lead.broker_agent_id)
                .execution_options(include_deleted=True)
            )
            if lead.broker_agent_id
            else None
        )
        protected_until = None
        if lead.broker_registered_at is not None:
            days: int = await SettingsService(self.session).get("broker_protection_days")
            protected_until = lead.broker_registered_at + timedelta(days=days)
        return LeadDetail.model_validate(
            {
                **LeadOut.model_validate(lead).model_dump(),
                "broker_company": CompanyBrief.model_validate(company, from_attributes=True)
                if company
                else None,
                "broker_agent": PersonBrief.model_validate(broker_agent, from_attributes=True)
                if broker_agent
                else None,
                "broker_protected_until": protected_until,
                "contact": await self.contacts.out(contact),
                "project": ProjectBrief.model_validate(project, from_attributes=True)
                if project
                else None,
                "assigned_to": PersonBrief.model_validate(assignee, from_attributes=True)
                if assignee
                else None,
                "team": TeamBrief.model_validate(team, from_attributes=True) if team else None,
                "referred_by": ContactBrief.model_validate(referrer, from_attributes=True)
                if referrer
                else None,
                "created_by_name": creator,
                "api_client_name": client,
                "lost_reason": LostReasonBrief.model_validate(reason) if reason else None,
            }
        )

    async def list(
        self,
        principal: Principal,
        params: PageParams,
        sort: str | None,
        *,
        q: str | None = None,
        stage: builtins.list[LeadStage] | None = None,
        source: builtins.list[LeadSource] | None = None,
        temperature: builtins.list[Temperature] | None = None,
        project_id: uuid.UUID | None = None,
        assigned_to_id: uuid.UUID | None = None,
        unassigned: bool | None = None,
        team_id: uuid.UUID | None = None,
        broker_company_id: uuid.UUID | None = None,
        open_only: bool = False,
        created_from: date | None = None,
        created_to: date | None = None,
        stage_changed_from: datetime | None = None,
    ) -> Page[LeadListItem]:
        assignee = aliased(User)
        primary_phone = (
            select(ContactPhone.phone_e164)
            .where(ContactPhone.contact_id == Contact.id, ContactPhone.deleted_at.is_(None))
            .order_by(ContactPhone.is_primary.desc(), ContactPhone.created_at)
            .limit(1)
            .correlate(Contact)
            .scalar_subquery()
        )
        next_visit = (
            select(func.min(SiteVisit.scheduled_at))
            .where(
                SiteVisit.lead_id == Lead.id,
                SiteVisit.status == VisitStatus.SCHEDULED,
                SiteVisit.deleted_at.is_(None),
            )
            .correlate(Lead)
            .scalar_subquery()
        )
        next_task = (
            select(func.min(Activity.due_at))
            .where(
                Activity.lead_id == Lead.id,
                Activity.type == ActivityType.TASK,
                Activity.completed_at.is_(None),
                Activity.deleted_at.is_(None),
            )
            .correlate(Lead)
            .scalar_subquery()
        )
        stmt = cast(
            Select[Any],
            select(
                Lead,
                Contact.full_name_ar,
                Contact.full_name_en,
                primary_phone,
                Project.name_ar,
                Project.name_en,
                assignee.full_name_ar,
                next_visit,
                next_task,
                BrokerCompany.name_ar,
                BrokerCompany.name_en,
            )
            .join(Contact, Contact.id == Lead.contact_id)
            .outerjoin(Project, Project.id == Lead.interest_project_id)
            .outerjoin(assignee, assignee.id == Lead.assigned_to_id)
            .outerjoin(BrokerCompany, BrokerCompany.id == Lead.broker_company_id),
        )
        stmt = scoped(stmt, lead_clause(principal))
        stmt = contact_search(stmt, q)
        conditions: builtins.list[Any] = []
        if stage:
            conditions.append(Lead.stage.in_(stage))
        if source:
            conditions.append(Lead.source.in_(source))
        if temperature:
            conditions.append(Lead.temperature.in_(temperature))
        conditions.extend(
            column == value
            for column, value in (
                (Lead.interest_project_id, project_id),
                (Lead.assigned_to_id, assigned_to_id),
                (Lead.team_id, team_id),
                (Lead.broker_company_id, broker_company_id),
            )
            if value is not None
        )
        if unassigned is not None:
            conditions.append(
                Lead.assigned_to_id.is_(None) if unassigned else Lead.assigned_to_id.is_not(None)
            )
        if open_only:
            conditions.append(Lead.stage.not_in(CLOSED_STAGES))
        if created_from is not None:
            conditions.append(Lead.created_at >= datetime.combine(created_from, time.min))
        if created_to is not None:
            conditions.append(Lead.created_at <= datetime.combine(created_to, time.max))
        if stage_changed_from is not None:
            conditions.append(Lead.stage_changed_at >= stage_changed_from)
        if conditions:
            stmt = stmt.where(*conditions)
        rows, total = await paginate_rows(self.session, stmt, params, LEAD_SORTER.parse(sort))
        items = [
            LeadListItem(
                id=lead.id,
                contact_id=lead.contact_id,
                contact_name_ar=name_ar,
                contact_name_en=name_en,
                primary_phone=phone,
                source=lead.source,
                stage=lead.stage,
                temperature=lead.temperature,
                score=lead.score,
                project_id=lead.interest_project_id,
                project_name_ar=project_ar,
                project_name_en=project_en,
                assigned_to_id=lead.assigned_to_id,
                assigned_to_name=assignee_name,
                team_id=lead.team_id,
                broker_company_id=lead.broker_company_id,
                broker_company_name_ar=broker_ar,
                broker_company_name_en=broker_en,
                budget_max=lead.budget_max,
                inquiry_count=lead.inquiry_count,
                last_inquiry_at=lead.last_inquiry_at,
                created_at=lead.created_at,
                stage_changed_at=lead.stage_changed_at,
                last_activity_at=lead.last_activity_at,
                next_visit_at=visit_at,
                next_task_due_at=task_due,
                version=lead.version,
            )
            for (
                lead,
                name_ar,
                name_en,
                phone,
                project_ar,
                project_en,
                assignee_name,
                visit_at,
                task_due,
                broker_ar,
                broker_en,
            ) in rows
        ]
        return make_page(items, total, params)

    async def assignees(self, principal: Principal) -> builtins.list[AssigneeOption]:
        """Who the caller can hand a lead to, with how many open leads each holds."""
        open_count = (
            select(func.count(Lead.id))
            .where(Lead.assigned_to_id == User.id, Lead.stage.not_in(CLOSED_STAGES))
            .correlate(User)
            .scalar_subquery()
        )
        stmt = (
            select(User, open_count)
            .where(User.is_active.is_(True), User.role.in_(SALES_ROLES))
            .order_by(User.full_name_ar)
        )
        if principal.scope is not DataScope.ALL:
            stmt = stmt.where(
                (User.team_id == principal.user.team_id)
                if principal.user.team_id is not None
                else (User.id == principal.id)
            )
        return [
            AssigneeOption(
                id=user.id,
                full_name_ar=user.full_name_ar,
                full_name_en=user.full_name_en,
                team_id=user.team_id,
                open_leads=count or 0,
            )
            for user, count in (await self.session.execute(stmt)).all()
        ]

    # ---------------- writing ----------------

    async def create(self, principal: Principal, data: LeadCreate) -> Lead:
        await self._project(data.interest_project_id)
        await self._check_broker(data.source, data.broker_company_id, data.broker_agent_id)
        if data.referred_by_contact_id is not None:
            await self.contacts.visible(principal, data.referred_by_contact_id)
        if data.contact is not None:
            contact = await self.contacts.create(principal, data.contact)
        else:
            assert data.contact_id is not None  # schema: exactly one is given
            contact = await self.contacts.visible(principal, data.contact_id, lock=True)

        existing = await self.open_lead(contact.id, data.interest_project_id)
        if existing is not None:
            owner = (
                await self.session.scalar(
                    select(User.full_name_ar).where(User.id == existing.assigned_to_id)
                )
                if existing.assigned_to_id
                else None
            )
            seen = await self.session.scalar(
                scoped(select(Lead.id).where(Lead.id == existing.id), lead_clause(principal))
            )
            raise Conflict(
                "This contact already has an open lead for this project",
                code=ErrorCode.OPEN_LEAD_EXISTS,
                extra={"lead_id": str(seen) if seen else None, "owner_name": owner},
            )

        team_id, assignee_id = await self._owner_for_new_lead(principal, data)
        now = utcnow()
        lead = Lead(
            contact_id=contact.id,
            source=data.source,
            source_meta=data.source_meta,
            referred_by_contact_id=data.referred_by_contact_id,
            broker_company_id=data.broker_company_id,
            broker_agent_id=data.broker_agent_id,
            broker_registered_at=now if data.broker_company_id else None,
            team_id=team_id,
            assigned_to_id=assignee_id,
            assigned_at=now if assignee_id else None,
            stage=LeadStage.NEW,
            stage_changed_at=now,
            last_inquiry_at=now,
            inquiry_count=1,
            interest_project_id=data.interest_project_id,
            interest_unit_types=data.interest_unit_types,
            bedrooms_min=data.bedrooms_min,
            budget_min=data.budget_min,
            budget_max=data.budget_max,
            payment_method=data.payment_method,
            expected_close_date=data.expected_close_date,
            notes=data.notes,
        )
        await self.rescore(lead)  # before the INSERT: one audit row, not two
        self.session.add(lead)
        await self.session.flush()
        record_creation(self.session, lead, principal.id)
        await self.session.flush()
        await about_lead(self.session, Kind.LEAD_ASSIGNED, lead.id, actor_id=principal.id)
        return lead

    async def update(self, principal: Principal, lead_id: uuid.UUID, data: LeadUpdate) -> Lead:
        lead = await self.visible(principal, lead_id, lock=True)
        check_version(lead.version, data.version)
        fields = updated_fields(data, required=("interest_unit_types",))
        if "interest_project_id" in fields:
            await self._project(data.interest_project_id)
        if "referred_by_contact_id" in fields and data.referred_by_contact_id is not None:
            if data.referred_by_contact_id == lead.contact_id:
                raise ValidationFailed(
                    "A contact can't refer themselves", extra={"field": "referred_by_contact_id"}
                )
            await self.contacts.visible(principal, data.referred_by_contact_id)
        broker_fields = fields & {"broker_company_id", "broker_agent_id"}
        if broker_fields:
            await self._set_broker(lead, data, broker_fields)
        apply_fields(lead, data, fields - broker_fields)
        if data.interest_unit_types is not None:
            lead.interest_unit_types = list(dict.fromkeys(data.interest_unit_types))
        if (
            lead.budget_min is not None
            and lead.budget_max is not None
            and lead.budget_min > lead.budget_max
        ):
            raise ValidationFailed(
                "The minimum budget is above the maximum", extra={"field": "budget_min"}
            )
        if fields & SCORING_FIELDS:
            await self.rescore(lead)
        await self.session.flush()
        return lead

    async def assign(self, principal: Principal, lead_id: uuid.UUID, data: LeadAssign) -> Lead:
        lead = await self.visible(principal, lead_id, lock=True)
        check_version(lead.version, data.version)
        if data.assigned_to_id is None:
            lead.assigned_to_id = None
            lead.assigned_at = None
        elif data.assigned_to_id != lead.assigned_to_id:
            user = await self.assignable(principal, data.assigned_to_id)
            lead.assigned_to_id = user.id
            lead.assigned_at = utcnow()
            if user.team_id is not None:
                lead.team_id = user.team_id
            await self.session.flush()
            await about_lead(self.session, Kind.LEAD_ASSIGNED, lead.id, actor_id=principal.id)
        await self.session.flush()
        return lead
