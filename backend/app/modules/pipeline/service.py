"""Pipeline: manual stage changes, the Kanban board, lost reasons and site visits.

Rules (PLAN.md §2.3):
- people move leads only between manual stages; reservation/contract/won belong to sales
  events (``STAGE_SYSTEM_MANAGED``)
- ``lost`` needs an active, non-system reason; closing a lead cancels its scheduled visit
- reopening a lost lead is refused while the contact has another open lead for the same
  project (one open lead per contact and project)
- a lead has at most one scheduled visit; it can't be booked in the past, and an agent
  isn't double-booked unless the caller says so
- completing a visit moves the lead forward to ``site_visit`` (never backwards)
"""

from __future__ import annotations

import builtins
import uuid
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.deps import Principal
from app.core.clock import utcnow
from app.core.editing import check_version
from app.core.errors import Conflict, ErrorCode, NotFound, ValidationFailed
from app.core.pagination import Page, PageParams, Sorter, make_page, paginate_rows
from app.modules.contacts.models import Contact, ContactPhone
from app.modules.inventory.models import Project
from app.modules.leads.labels import stage_params
from app.modules.leads.models import Lead, LeadSource, LeadStage, Temperature
from app.modules.leads.scope import lead_clause
from app.modules.leads.service import LeadService
from app.modules.notifications.catalog import Kind
from app.modules.notifications.events import about_lead
from app.modules.pipeline.models import LostReason, SiteVisit, VisitStatus
from app.modules.pipeline.schemas import (
    Board,
    BoardColumn,
    LostReasonCreate,
    LostReasonUpdate,
    StageChange,
    VisitClose,
    VisitCreate,
    VisitOut,
    VisitUpdate,
)
from app.modules.pipeline.stages import SYSTEM_STAGES, advance, move
from app.modules.users.models import User

# A visit may be booked a few minutes "late" (the form was open a while).
BOOKING_GRACE = timedelta(minutes=5)
CLOSED_COLUMNS = frozenset({LeadStage.WON, LeadStage.LOST})

VISIT_SORTER = Sorter(
    {"scheduled_at": SiteVisit.scheduled_at, "created_at": SiteVisit.created_at},
    default="scheduled_at",
    tiebreaker=SiteVisit.id,
)


def _reason_not_found() -> NotFound:
    return NotFound("Lost reason not found", code=ErrorCode.LOST_REASON_NOT_FOUND)


def _visit_not_found() -> NotFound:
    return NotFound("Site visit not found", code=ErrorCode.VISIT_NOT_FOUND)


class PipelineService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.leads = LeadService(session)

    # ---------------- lost reasons ----------------

    async def lost_reasons(self, *, include_inactive: bool = False) -> list[LostReason]:
        stmt = select(LostReason).order_by(LostReason.sort_order, LostReason.name_ar)
        if not include_inactive:
            stmt = stmt.where(LostReason.is_active.is_(True))
        return list(await self.session.scalars(stmt))

    async def _reason(self, reason_id: uuid.UUID, *, lock: bool = False) -> LostReason:
        stmt = select(LostReason).where(LostReason.id == reason_id)
        if lock:
            stmt = stmt.with_for_update()
        reason: LostReason | None = await self.session.scalar(stmt)
        if reason is None:
            raise _reason_not_found()
        return reason

    async def _name_free(self, name_ar: str, *, exclude: uuid.UUID | None = None) -> None:
        stmt = select(LostReason.id).where(func.lower(LostReason.name_ar) == name_ar.lower())
        if exclude is not None:
            stmt = stmt.where(LostReason.id != exclude)
        if await self.session.scalar(stmt) is not None:
            raise Conflict(
                "A reason with this name already exists",
                code=ErrorCode.CODE_TAKEN,
                extra={"field": "name_ar"},
            )

    async def create_reason(self, data: LostReasonCreate) -> LostReason:
        await self._name_free(data.name_ar)
        reason = LostReason(name_ar=data.name_ar, name_en=data.name_en, sort_order=data.sort_order)
        self.session.add(reason)
        await self.session.flush()
        return reason

    async def update_reason(self, reason_id: uuid.UUID, data: LostReasonUpdate) -> LostReason:
        reason = await self._reason(reason_id, lock=True)
        check_version(reason.version, data.version)
        fields = data.model_fields_set - {"version"}
        if "name_ar" in fields:
            if data.name_ar is None:
                raise ValidationFailed("name_ar can't be empty", extra={"field": "name_ar"})
            await self._name_free(data.name_ar, exclude=reason.id)
            reason.name_ar = data.name_ar
        if "name_en" in fields:
            reason.name_en = data.name_en
        if "sort_order" in fields and data.sort_order is not None:
            reason.sort_order = data.sort_order
        if "is_active" in fields and data.is_active is not None:
            if reason.is_system and not data.is_active:
                raise ValidationFailed(
                    "The system uses this reason; it can't be turned off",
                    code=ErrorCode.LOST_REASON_INVALID,
                    extra={"field": "is_active"},
                )
            reason.is_active = data.is_active
        await self.session.flush()
        return reason

    # ---------------- stages ----------------

    async def change_stage(
        self, principal: Principal, lead_id: uuid.UUID, data: StageChange
    ) -> Lead:
        lead = await self.leads.visible(principal, lead_id, lock=True)
        check_version(lead.version, data.version)
        if data.stage == lead.stage:
            return lead
        if data.stage in SYSTEM_STAGES or lead.stage in SYSTEM_STAGES:
            raise ValidationFailed(
                "Reservation, contract and won are set by sales events, not by hand",
                code=ErrorCode.STAGE_SYSTEM_MANAGED,
                extra={"field": "stage", "from": lead.stage.value, "to": data.stage.value},
            )

        reason: LostReason | None = None
        if data.stage is LeadStage.LOST:
            if data.lost_reason_id is None:
                raise ValidationFailed(
                    "Choose why the lead was lost",
                    code=ErrorCode.LOST_REASON_REQUIRED,
                    extra={"field": "lost_reason_id"},
                )
            reason = await self.session.scalar(
                select(LostReason).where(LostReason.id == data.lost_reason_id)
            )
            if reason is None or not reason.is_active or reason.is_system:
                raise ValidationFailed(
                    "This reason can't be chosen",
                    code=ErrorCode.LOST_REASON_INVALID,
                    extra={"field": "lost_reason_id"},
                )
        elif lead.stage is LeadStage.LOST:
            other = await self.leads.open_lead(lead.contact_id, lead.interest_project_id)
            if other is not None and other.id != lead.id:
                raise Conflict(
                    "This contact already has another open lead for this project",
                    code=ErrorCode.OPEN_LEAD_EXISTS,
                    extra={"lead_id": str(other.id)},
                )

        before = lead.stage
        move(
            self.session,
            lead,
            data.stage,
            actor_id=principal.id,
            lost_reason_id=reason.id if reason else None,
            lost_notes=data.lost_notes,
            note=data.note,
        )
        if reason is not None:
            await self._cancel_visits(lead, reason.name_ar)
            # A lost client doesn't keep a unit on hold for others to wait on.
            from app.modules.sales.service import SalesService  # noqa: PLC0415 - import cycle

            await SalesService(self.session).release_lead_holds(lead, reason.name_ar)
        await self.session.flush()
        # The owner hears when someone else (their manager, say) moves their lead.
        await about_lead(
            self.session,
            Kind.LEAD_STAGE_CHANGED,
            lead.id,
            actor_id=principal.id,
            **stage_params("from_stage", before.value),
            **stage_params("to_stage", data.stage.value),
        )
        return lead

    async def _cancel_visits(self, lead: Lead, why: str) -> None:
        visits = await self.session.scalars(
            select(SiteVisit)
            .where(SiteVisit.lead_id == lead.id, SiteVisit.status == VisitStatus.SCHEDULED)
            .with_for_update()
        )
        now = utcnow()
        for visit in visits:
            visit.status = VisitStatus.CANCELLED
            visit.cancel_reason = why[:300]
            visit.closed_at = now

    async def board(
        self,
        principal: Principal,
        *,
        per_column: int,
        closed_within_days: int,
        sort: str | None = None,
        q: str | None = None,
        source: builtins.list[LeadSource] | None = None,
        temperature: builtins.list[Temperature] | None = None,
        project_id: uuid.UUID | None = None,
        assigned_to_id: uuid.UUID | None = None,
        unassigned: bool | None = None,
        team_id: uuid.UUID | None = None,
    ) -> Board:
        """Every stage as a column: its count and the first cards (same filters as the
        list). Won and lost show only leads closed in the last ``closed_within_days``."""
        params = PageParams(page=1, size=per_column)
        since = utcnow() - timedelta(days=closed_within_days)
        columns = []
        for stage in LeadStage:
            page = await self.leads.list(
                principal,
                params,
                sort or "-score",
                q=q,
                stage=[stage],
                source=source,
                temperature=temperature,
                project_id=project_id,
                assigned_to_id=assigned_to_id,
                unassigned=unassigned,
                team_id=team_id,
                stage_changed_from=since if stage in CLOSED_COLUMNS else None,
            )
            columns.append(
                BoardColumn(
                    stage=stage,
                    system_managed=stage in SYSTEM_STAGES,
                    total=page.total,
                    items=page.items,
                )
            )
        return Board(columns=columns, closed_within_days=closed_within_days)


class VisitService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.leads = LeadService(session)

    # ---------------- reading ----------------

    @staticmethod
    def select_out() -> Select[Any]:
        """Visits with the names a screen needs, unscoped: callers add the scope."""
        agent = aliased(User)
        phone = (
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
                SiteVisit,
                Lead.contact_id,
                Contact.full_name_ar,
                Contact.full_name_en,
                phone,
                Project.name_ar,
                Project.name_en,
                agent.full_name_ar,
            )
            .join(Lead, Lead.id == SiteVisit.lead_id)
            .join(Contact, Contact.id == Lead.contact_id)
            .join(Project, Project.id == SiteVisit.project_id)
            .join(agent, agent.id == SiteVisit.agent_id),
        )

    def _base(self, principal: Principal) -> Select[Any]:
        stmt = self.select_out()
        clause = lead_clause(principal)
        # The agent showing the client around sees the visit even if the lead isn't theirs.
        return (
            stmt if clause is None else stmt.where(or_(clause, SiteVisit.agent_id == principal.id))
        )

    @staticmethod
    def out(row: Any) -> VisitOut:
        visit, contact_id, name_ar, name_en, phone, project_ar, project_en, agent_name = row
        return VisitOut.model_validate(visit).model_copy(
            update={
                "contact_id": contact_id,
                "contact_name_ar": name_ar,
                "contact_name_en": name_en,
                "contact_phone": phone,
                "project_name_ar": project_ar,
                "project_name_en": project_en,
                "agent_name": agent_name,
            }
        )

    async def get(self, principal: Principal, visit_id: uuid.UUID) -> VisitOut:
        row = (
            await self.session.execute(self._base(principal).where(SiteVisit.id == visit_id))
        ).first()
        if row is None:
            raise _visit_not_found()
        return self.out(row)

    async def list(
        self,
        principal: Principal,
        params: PageParams,
        sort: str | None,
        *,
        lead_id: uuid.UUID | None = None,
        agent_id: uuid.UUID | None = None,
        project_id: uuid.UUID | None = None,
        status: builtins.list[VisitStatus] | None = None,
        scheduled_from: datetime | None = None,
        scheduled_to: datetime | None = None,
    ) -> Page[VisitOut]:
        stmt = self._base(principal)
        if lead_id is not None:
            stmt = stmt.where(SiteVisit.lead_id == lead_id)
        if agent_id is not None:
            stmt = stmt.where(SiteVisit.agent_id == agent_id)
        if project_id is not None:
            stmt = stmt.where(SiteVisit.project_id == project_id)
        if status:
            stmt = stmt.where(SiteVisit.status.in_(status))
        if scheduled_from is not None:
            stmt = stmt.where(SiteVisit.scheduled_at >= scheduled_from)
        if scheduled_to is not None:
            stmt = stmt.where(SiteVisit.scheduled_at < scheduled_to)
        rows, total = await paginate_rows(self.session, stmt, params, VISIT_SORTER.parse(sort))
        return make_page([self.out(row) for row in rows], total, params)

    async def _visible(self, principal: Principal, visit_id: uuid.UUID) -> SiteVisit:
        stmt = (
            select(SiteVisit)
            .join(Lead, Lead.id == SiteVisit.lead_id)
            .where(SiteVisit.id == visit_id)
            .with_for_update(of=SiteVisit)
            .execution_options(populate_existing=True)
        )
        clause = lead_clause(principal)
        if clause is not None:
            stmt = stmt.where(or_(clause, SiteVisit.agent_id == principal.id))
        visit: SiteVisit | None = await self.session.scalar(stmt)
        if visit is None:
            raise _visit_not_found()
        return visit

    # ---------------- writing ----------------

    @staticmethod
    def _check_future(when: datetime) -> None:
        if when < utcnow() - BOOKING_GRACE:
            raise ValidationFailed(
                "A visit can't be booked in the past",
                code=ErrorCode.VISIT_IN_PAST,
                extra={"field": "scheduled_at"},
            )

    async def _check_agent_free(
        self,
        agent_id: uuid.UUID,
        start: datetime,
        minutes: int,
        *,
        exclude: uuid.UUID | None = None,
    ) -> None:
        end = start + timedelta(minutes=minutes)
        stmt = select(SiteVisit.id, SiteVisit.scheduled_at).where(
            SiteVisit.agent_id == agent_id,
            SiteVisit.status == VisitStatus.SCHEDULED,
            SiteVisit.scheduled_at < end,
            SiteVisit.scheduled_at + func.make_interval(0, 0, 0, 0, 0, SiteVisit.duration_min)
            > start,
        )
        if exclude is not None:
            stmt = stmt.where(SiteVisit.id != exclude)
        clash = (await self.session.execute(stmt.limit(1))).first()
        if clash is not None:
            raise Conflict(
                "The agent has another visit at this time",
                code=ErrorCode.VISIT_AGENT_BUSY,
                extra={"visit_id": str(clash.id), "scheduled_at": clash.scheduled_at.isoformat()},
            )

    async def create(self, principal: Principal, data: VisitCreate) -> SiteVisit:
        lead = await self.leads.visible(principal, data.lead_id, lock=True)
        if not lead.is_open:
            raise ValidationFailed(
                "This lead is closed", code=ErrorCode.LEAD_CLOSED, extra={"field": "lead_id"}
            )
        self._check_future(data.scheduled_at)
        project_id = data.project_id or lead.interest_project_id
        if project_id is None:
            raise ValidationFailed(
                "Choose the project to visit",
                code=ErrorCode.PROJECT_NOT_FOUND,
                extra={"field": "project_id"},
            )
        if await self.session.scalar(select(Project.id).where(Project.id == project_id)) is None:
            raise ValidationFailed(
                "Project not found",
                code=ErrorCode.PROJECT_NOT_FOUND,
                extra={"field": "project_id"},
            )
        agent_id = data.agent_id or lead.assigned_to_id or principal.id
        if agent_id != principal.id:
            await self.leads.assignable(principal, agent_id)
        scheduled = await self.session.scalar(
            select(SiteVisit.id).where(
                SiteVisit.lead_id == lead.id, SiteVisit.status == VisitStatus.SCHEDULED
            )
        )
        if scheduled is not None:
            raise Conflict(
                "This lead already has a scheduled visit; reschedule it instead",
                code=ErrorCode.VISIT_ALREADY_SCHEDULED,
                extra={"visit_id": str(scheduled)},
            )
        if not data.allow_overlap:
            await self._check_agent_free(agent_id, data.scheduled_at, data.duration_min)
        visit = SiteVisit(
            lead_id=lead.id,
            project_id=project_id,
            agent_id=agent_id,
            scheduled_at=data.scheduled_at,
            duration_min=data.duration_min,
            notes=data.notes,
        )
        self.session.add(visit)
        await self.session.flush()
        return visit

    @staticmethod
    def _require_scheduled(visit: SiteVisit) -> None:
        if visit.status is not VisitStatus.SCHEDULED:
            raise ValidationFailed(
                "This visit is already closed",
                code=ErrorCode.VISIT_NOT_SCHEDULED,
                extra={"status": visit.status.value},
            )

    async def update(
        self, principal: Principal, visit_id: uuid.UUID, data: VisitUpdate
    ) -> SiteVisit:
        visit = await self._visible(principal, visit_id)
        check_version(visit.version, data.version)
        self._require_scheduled(visit)
        fields = data.model_fields_set - {"version", "allow_overlap"}
        start = visit.scheduled_at
        if data.scheduled_at is not None and data.scheduled_at != visit.scheduled_at:
            self._check_future(data.scheduled_at)
            start = data.scheduled_at
        minutes = (
            data.duration_min
            if "duration_min" in fields and data.duration_min is not None
            else visit.duration_min
        )
        agent_id = visit.agent_id
        if "agent_id" in fields and data.agent_id is not None and data.agent_id != visit.agent_id:
            if data.agent_id != principal.id:
                await self.leads.assignable(principal, data.agent_id)
            agent_id = data.agent_id
        changed_slot = (
            start != visit.scheduled_at
            or minutes != visit.duration_min
            or agent_id != visit.agent_id
        )
        if changed_slot and not data.allow_overlap:
            await self._check_agent_free(agent_id, start, minutes, exclude=visit.id)
        if start != visit.scheduled_at:
            visit.scheduled_at = start
            visit.reschedule_count += 1
            visit.reminder_24h_sent_at = None
            visit.reminder_1h_sent_at = None
        visit.duration_min = minutes
        visit.agent_id = agent_id
        if "notes" in fields:
            visit.notes = data.notes
        await self.session.flush()
        return visit

    async def close(self, principal: Principal, visit_id: uuid.UUID, data: VisitClose) -> SiteVisit:
        visit = await self._visible(principal, visit_id)
        check_version(visit.version, data.version)
        self._require_scheduled(visit)
        now = utcnow()
        if data.status is not VisitStatus.CANCELLED and visit.scheduled_at > now:
            raise ValidationFailed(
                "The visit hasn't happened yet",
                code=ErrorCode.VISIT_NOT_DUE,
                extra={"field": "status"},
            )
        visit.status = data.status
        visit.closed_at = now
        visit.outcome_notes = data.outcome_notes
        if data.status is VisitStatus.CANCELLED:
            visit.cancel_reason = data.cancel_reason
        if data.status is VisitStatus.COMPLETED:
            lead = await self.session.scalar(
                select(Lead).where(Lead.id == visit.lead_id).with_for_update()
            )
            if lead is not None:
                advance(self.session, lead, LeadStage.SITE_VISIT, actor_id=principal.id)
                if lead.last_activity_at is None or lead.last_activity_at < now:
                    lead.last_activity_at = now
        await self.session.flush()
        return visit
