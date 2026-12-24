"""Activities and the lead/contact timeline (PLAN.md §2.6).

Rules:
- an activity hangs off a lead (its contact is filled in) or a contact
- inquiries come only from lead capture and can't be edited or deleted
- logging a conversation (call, WhatsApp, meeting, email) refreshes the lead's last
  activity; a real one (anything but an unanswered call) moves a new lead to contacted
- a task has an owner and a due time; managers may give tasks to their team
- who may edit: the author, or a manager; a task's owner may tick it done

The timeline is a ``UNION ALL`` of activities, stage changes, site visits and the lead
edits worth showing (from the audit log): one sort, one page, nothing stored twice.
"""

from __future__ import annotations

import builtins
import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Literal, cast

from sqlalchemy import (
    ColumnElement,
    Select,
    String,
    and_,
    exists,
    func,
    literal,
    or_,
    select,
    union_all,
)
from sqlalchemy import cast as sql_cast
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.deps import Principal
from app.core.clock import utcnow
from app.core.editing import check_version, soft_delete
from app.core.errors import ErrorCode, NotFound, PermissionDenied, ValidationFailed
from app.core.pagination import Page, PageParams, Sorter, make_page, paginate_rows
from app.core.permissions import Permission
from app.modules.activities.models import (
    CONTACT_TYPES,
    Activity,
    ActivityType,
    CallOutcome,
)
from app.modules.activities.schemas import (
    ActivityCreate,
    ActivityOut,
    ActivityUpdate,
    ChangeEvent,
    StageEvent,
    TimelineItem,
    TimelineKind,
)
from app.modules.audit.models import AuditLog
from app.modules.contacts.models import Contact
from app.modules.inventory.models import Unit
from app.modules.leads.models import Lead, LeadStage
from app.modules.leads.schemas import LostReasonBrief
from app.modules.leads.scope import contact_clause, lead_clause
from app.modules.leads.service import LeadService
from app.modules.notifications.catalog import Kind
from app.modules.notifications.events import task_notice
from app.modules.notifications.facts import user_names
from app.modules.notifications.service import notify
from app.modules.pipeline.models import LeadStageHistory, LostReason, SiteVisit
from app.modules.pipeline.service import VisitService
from app.modules.pipeline.stages import advance
from app.modules.users.models import User

# A call logged "now" from a phone whose clock runs a little fast is still fine.
FUTURE_GRACE = timedelta(minutes=5)

# Lead edits shown on the timeline; score, stage and bookkeeping columns are left out.
TRACKED_FIELDS = (
    "assigned_to_id",
    "interest_project_id",
    "interest_unit_types",
    "bedrooms_min",
    "budget_min",
    "budget_max",
    "payment_method",
    "expected_close_date",
    "notes",
    "referred_by_contact_id",
)

TaskStatus = Literal["open", "overdue", "done"]

ACTIVITY_SORTER = Sorter(
    {
        "occurred_at": Activity.occurred_at,
        "due_at": Activity.due_at,
        "created_at": Activity.created_at,
    },
    default="-occurred_at",
    tiebreaker=Activity.id,
)


def _not_found() -> NotFound:
    return NotFound("Activity not found", code=ErrorCode.ACTIVITY_NOT_FOUND)


def activity_clause(principal: Principal) -> ColumnElement[bool] | None:
    """Activities the caller may see: theirs, or on a lead/contact in their scope."""
    leads = lead_clause(principal)
    if leads is None:
        return None
    contacts = contact_clause(principal)
    lead_visible = exists(select(Lead.id).where(Lead.id == Activity.lead_id, leads))
    # The outer query joins Contact for names: keep this one's own Contact in its FROM.
    contact_visible = exists(
        select(Contact.id)
        .where(Contact.id == Activity.contact_id, cast(Any, contacts))
        .correlate_except(Contact)
    )
    return or_(
        Activity.assigned_to_id == principal.id,
        Activity.created_by_id == principal.id,
        and_(Activity.lead_id.is_not(None), lead_visible),
        and_(Activity.lead_id.is_(None), contact_visible),
    )


class ActivityService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.leads = LeadService(session)

    # ---------------- reading ----------------

    @staticmethod
    def _select() -> Select[Any]:
        creator, owner, finisher = aliased(User), aliased(User), aliased(User)
        return cast(
            Select[Any],
            select(
                Activity,
                creator.full_name_ar,
                owner.full_name_ar,
                finisher.full_name_ar,
                Contact.full_name_ar,
                Contact.full_name_en,
                Unit.code,
            )
            .outerjoin(creator, creator.id == Activity.created_by_id)
            .outerjoin(owner, owner.id == Activity.assigned_to_id)
            .outerjoin(finisher, finisher.id == Activity.completed_by_id)
            .outerjoin(Contact, Contact.id == Activity.contact_id)
            .outerjoin(Unit, Unit.id == Activity.unit_id),
        )

    @staticmethod
    def _out(row: Any) -> ActivityOut:
        activity, creator, owner, finisher, name_ar, name_en, unit_code = row
        return ActivityOut.model_validate(activity).model_copy(
            update={
                "created_by_name": creator,
                "assigned_to_name": owner,
                "completed_by_name": finisher,
                "contact_name_ar": name_ar,
                "contact_name_en": name_en,
                "unit_code": unit_code,
            }
        )

    async def get(self, principal: Principal, activity_id: uuid.UUID) -> ActivityOut:
        stmt = self._select().where(Activity.id == activity_id)
        clause = activity_clause(principal)
        if clause is not None:
            stmt = stmt.where(clause)
        row = (await self.session.execute(stmt)).first()
        if row is None:
            raise _not_found()
        return self._out(row)

    async def list(
        self,
        principal: Principal,
        params: PageParams,
        sort: str | None,
        *,
        lead_id: uuid.UUID | None = None,
        contact_id: uuid.UUID | None = None,
        type: builtins.list[ActivityType] | None = None,
        assigned_to_id: uuid.UUID | None = None,
        mine: bool = False,
        task_status: TaskStatus | None = None,
        due_before: datetime | None = None,
    ) -> Page[ActivityOut]:
        stmt = self._select()
        clause = activity_clause(principal)
        if clause is not None:
            stmt = stmt.where(clause)
        if lead_id is not None:
            stmt = stmt.where(Activity.lead_id == lead_id)
        if contact_id is not None:
            stmt = stmt.where(Activity.contact_id == contact_id)
        if type:
            stmt = stmt.where(Activity.type.in_(type))
        if assigned_to_id is not None:
            stmt = stmt.where(Activity.assigned_to_id == assigned_to_id)
        if mine:
            stmt = stmt.where(Activity.assigned_to_id == principal.id)
        if task_status is not None:
            stmt = stmt.where(Activity.type == ActivityType.TASK)
            if task_status == "done":
                stmt = stmt.where(Activity.completed_at.is_not(None))
            else:
                stmt = stmt.where(Activity.completed_at.is_(None))
            if task_status == "overdue":
                stmt = stmt.where(Activity.due_at < utcnow())
        if due_before is not None:
            stmt = stmt.where(Activity.due_at < due_before)
        rows, total = await paginate_rows(self.session, stmt, params, ACTIVITY_SORTER.parse(sort))
        return make_page([self._out(row) for row in rows], total, params)

    async def _visible(self, principal: Principal, activity_id: uuid.UUID) -> Activity:
        stmt = (
            select(Activity)
            .where(Activity.id == activity_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        clause = activity_clause(principal)
        if clause is not None:
            stmt = stmt.where(clause)
        activity: Activity | None = await self.session.scalar(stmt)
        if activity is None:
            raise _not_found()
        return activity

    # ---------------- writing ----------------

    async def _task_owner(self, principal: Principal, user_id: uuid.UUID | None) -> uuid.UUID:
        if user_id is None or user_id == principal.id:
            return principal.id
        if not principal.can(Permission.LEADS_ASSIGN):
            raise PermissionDenied(
                "Only a sales manager can give tasks to someone else",
                extra={"required": [Permission.LEADS_ASSIGN.value]},
            )
        user = await self.leads.assignable(principal, user_id)
        return user.id

    @staticmethod
    def _check_not_future(when: datetime) -> None:
        if when > utcnow() + FUTURE_GRACE:
            raise ValidationFailed(
                "This hasn't happened yet; create a task for it instead",
                code=ErrorCode.ACTIVITY_IN_FUTURE,
                extra={"field": "occurred_at"},
            )

    def _touch_lead(self, lead: Lead, activity: Activity, actor_id: uuid.UUID) -> None:
        if activity.type not in CONTACT_TYPES:
            return
        if lead.last_activity_at is None or lead.last_activity_at < activity.occurred_at:
            lead.last_activity_at = activity.occurred_at
        reached = activity.type is not ActivityType.CALL or activity.call_outcome in (
            None,
            CallOutcome.ANSWERED,
        )
        if reached and lead.stage is LeadStage.NEW:
            advance(self.session, lead, LeadStage.CONTACTED, actor_id=actor_id)

    async def create(self, principal: Principal, data: ActivityCreate) -> Activity:
        lead: Lead | None = None
        if data.lead_id is not None:
            lead = await self.leads.visible(principal, data.lead_id, lock=True)
            if data.contact_id is not None and data.contact_id != lead.contact_id:
                raise ValidationFailed(
                    "The contact isn't this lead's contact", extra={"field": "contact_id"}
                )
            contact_id = lead.contact_id
        else:
            assert data.contact_id is not None  # schema: one of them is given
            contact_id = (await self.leads.contacts.visible(principal, data.contact_id)).id
        if data.unit_id is not None and (
            await self.session.scalar(select(Unit.id).where(Unit.id == data.unit_id)) is None
        ):
            raise ValidationFailed(
                "Unit not found", code=ErrorCode.UNIT_NOT_FOUND, extra={"field": "unit_id"}
            )

        now = utcnow()
        is_task = data.type is ActivityType.TASK
        occurred = now if is_task or data.occurred_at is None else data.occurred_at
        if not is_task:
            self._check_not_future(occurred)
        activity = Activity(
            type=data.type,
            direction=data.direction,
            subject=data.subject,
            body=data.body,
            call_outcome=data.call_outcome,
            duration_sec=data.duration_sec,
            occurred_at=occurred,
            contact_id=contact_id,
            lead_id=lead.id if lead else None,
            unit_id=data.unit_id,
            assigned_to_id=await self._task_owner(principal, data.assigned_to_id)
            if is_task
            else None,
            due_at=data.due_at if is_task else None,
            priority=data.priority,
        )
        self.session.add(activity)
        if lead is not None:
            self._touch_lead(lead, activity, principal.id)
        await self.session.flush()
        if is_task:
            await self._tell_owner(principal, activity)
        return activity

    async def _tell_owner(self, principal: Principal, task: Activity) -> None:
        """A task someone else gives you is announced (your own is not: you're the actor)."""
        await notify(
            self.session,
            task_notice(
                Kind.TASK_ASSIGNED, task, actor_id=principal.id,
                **await user_names(self.session, principal.id),
            ),
        )  # fmt: skip

    def _may_edit(self, principal: Principal, activity: Activity) -> bool:
        return activity.created_by_id == principal.id or principal.can(Permission.LEADS_ASSIGN)

    async def update(
        self, principal: Principal, activity_id: uuid.UUID, data: ActivityUpdate
    ) -> Activity:
        activity = await self._visible(principal, activity_id)
        check_version(activity.version, data.version)
        if activity.type is ActivityType.INQUIRY:
            raise ValidationFailed(
                "Inquiries are kept as received", code=ErrorCode.ACTIVITY_READ_ONLY
            )
        fields = data.model_fields_set - {"version"}
        is_task = activity.type is ActivityType.TASK
        owner_ticking = (
            is_task and activity.assigned_to_id == principal.id and fields <= {"completed"}
        )
        if not (owner_ticking or self._may_edit(principal, activity)):
            raise PermissionDenied("Only the author or a manager can change this activity")

        self._check_fields(activity, data, fields)
        for name in ("subject", "body", "direction", "call_outcome", "duration_sec"):
            if name in fields:
                setattr(activity, name, getattr(data, name))
        if data.priority is not None:
            activity.priority = data.priority
        if is_task and activity.subject is None:
            raise ValidationFailed("A task needs a title", extra={"field": "subject"})
        if activity.type is ActivityType.NOTE and activity.body is None:
            raise ValidationFailed("Write the note", extra={"field": "body"})
        if data.occurred_at is not None and not is_task:
            self._check_not_future(data.occurred_at)
            activity.occurred_at = data.occurred_at
        new_owner = await self._update_task(principal, activity, data, fields)
        await self.session.flush()
        if new_owner and activity.completed_at is None:
            await self._tell_owner(principal, activity)
        return activity

    async def _update_task(
        self, principal: Principal, task: Activity, data: ActivityUpdate, fields: set[str]
    ) -> bool:
        """Due time, owner and done mark; returns whether the task changed hands."""
        if data.due_at is not None and data.due_at != task.due_at:
            task.due_at = data.due_at
            task.due_notice_at = None  # remind the new time
        new_owner = False
        if "assigned_to_id" in fields:
            owner = await self._task_owner(principal, data.assigned_to_id)
            new_owner = owner != task.assigned_to_id
            task.assigned_to_id = owner
        if data.completed and task.completed_at is None:
            task.completed_at = utcnow()
            task.completed_by_id = principal.id
        elif data.completed is False:
            task.completed_at = None
            task.completed_by_id = None
        return new_owner

    @staticmethod
    def _check_fields(activity: Activity, data: ActivityUpdate, fields: set[str]) -> None:
        task_only = {"due_at", "assigned_to_id", "completed"} & fields
        if task_only and activity.type is not ActivityType.TASK:
            raise ValidationFailed(
                "Only tasks have a due time, an owner or a done mark",
                extra={"field": sorted(task_only)[0]},
            )
        if data.call_outcome is not None and activity.type is not ActivityType.CALL:
            raise ValidationFailed("Only calls have an outcome", extra={"field": "call_outcome"})
        if "due_at" in fields and data.due_at is None:
            raise ValidationFailed("A task needs a due time", extra={"field": "due_at"})

    async def delete(self, principal: Principal, activity_id: uuid.UUID, version: int) -> None:
        activity = await self._visible(principal, activity_id)
        check_version(activity.version, version)
        if activity.type is ActivityType.INQUIRY:
            raise ValidationFailed(
                "Inquiries are kept as received", code=ErrorCode.ACTIVITY_READ_ONLY
            )
        if not self._may_edit(principal, activity):
            raise PermissionDenied("Only the author or a manager can delete this activity")
        soft_delete(activity, principal.id)
        await self.session.flush()

    # ---------------- timeline ----------------

    async def lead_timeline(
        self,
        principal: Principal,
        lead_id: uuid.UUID,
        params: PageParams,
        kinds: builtins.list[TimelineKind] | None = None,
    ) -> Page[TimelineItem]:
        lead = await self.leads.visible(principal, lead_id)
        return await self._timeline(
            params,
            kinds,
            activities=Activity.lead_id == lead.id,
            leads=LeadStageHistory.lead_id == lead.id,
            visits=SiteVisit.lead_id == lead.id,
            changes=AuditLog.entity_id == lead.id,
        )

    async def contact_timeline(
        self,
        principal: Principal,
        contact_id: uuid.UUID,
        params: PageParams,
        kinds: builtins.list[TimelineKind] | None = None,
    ) -> Page[TimelineItem]:
        contact = await self.leads.contacts.visible(principal, contact_id)
        visible = select(Lead.id).where(Lead.contact_id == contact.id)
        clause = lead_clause(principal)
        if clause is not None:
            visible = visible.where(clause)
        return await self._timeline(
            params,
            kinds,
            activities=and_(
                Activity.contact_id == contact.id,
                or_(Activity.lead_id.is_(None), Activity.lead_id.in_(visible)),
            ),
            leads=LeadStageHistory.lead_id.in_(visible),
            visits=SiteVisit.lead_id.in_(visible),
            changes=AuditLog.entity_id.in_(visible),
        )

    async def _timeline(
        self,
        params: PageParams,
        kinds: builtins.list[TimelineKind] | None,
        *,
        activities: ColumnElement[bool],
        leads: ColumnElement[bool],
        visits: ColumnElement[bool],
        changes: ColumnElement[bool],
    ) -> Page[TimelineItem]:
        parts: dict[TimelineKind, Select[Any]] = {
            "activity": select(
                literal("activity").label("kind"),
                sql_cast(Activity.id, String).label("ref"),
                Activity.occurred_at.label("at"),
            ).where(activities, Activity.deleted_at.is_(None)),
            "stage": select(
                literal("stage"),
                sql_cast(LeadStageHistory.id, String),
                LeadStageHistory.changed_at,
            ).where(leads),
            "visit": select(
                literal("visit"), sql_cast(SiteVisit.id, String), SiteVisit.scheduled_at
            ).where(visits, SiteVisit.deleted_at.is_(None)),
            "change": select(
                literal("change"), sql_cast(AuditLog.id, String), AuditLog.occurred_at
            ).where(
                changes,
                AuditLog.entity_type == "leads",
                AuditLog.action == "update",
                AuditLog.changed_fields.overlap(list(TRACKED_FIELDS)),
            ),
        }
        chosen = [parts[k] for k in parts if not kinds or k in kinds]
        union = union_all(*chosen).subquery("timeline")
        total = await self.session.scalar(select(func.count()).select_from(union)) or 0
        rows = (
            await self.session.execute(
                select(union.c.kind, union.c.ref, union.c.at)
                .order_by(union.c.at.desc(), union.c.kind, union.c.ref)
                .limit(params.size)
                .offset(params.offset)
            )
        ).all()
        items = await self._expand(list(rows))
        return make_page(items, total, params)

    async def _names(self, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
        if not ids:
            return {}
        result = await self.session.execute(
            select(User.id, User.full_name_ar).where(User.id.in_(ids))
        )
        return dict(result.all())

    async def _expand(self, rows: builtins.list[Any]) -> builtins.list[TimelineItem]:
        refs: dict[str, builtins.list[str]] = defaultdict(list)
        for kind, ref, _ in rows:
            refs[kind].append(ref)
        loaders = {
            "activity": self._activity_items,
            "stage": self._stage_items,
            "visit": self._visit_items,
            "change": self._change_items,
        }
        built: dict[tuple[str, str], Built] = {}
        for kind, loader in loaders.items():
            if refs[kind]:
                for ref, loaded in (await loader(refs[kind])).items():
                    built[(kind, ref)] = loaded

        people = {actor for _, actor in built.values() if actor is not None}
        for item, _ in built.values():
            if item.change is not None:
                for side in (item.change.before, item.change.after):
                    if side.get("assigned_to_id"):
                        people.add(uuid.UUID(side["assigned_to_id"]))
        names = await self._names(people)

        items: builtins.list[TimelineItem] = []
        for kind, ref, _ in rows:
            entry = built.get((kind, ref))
            if entry is None:  # pragma: no cover - deleted between the two queries
                continue
            item, actor = entry
            update: dict[str, Any] = {}
            if item.actor_name is None and actor is not None:
                update["actor_name"] = names.get(actor)
            if item.change is not None:
                update["change"] = _with_names(item.change, names)
            items.append(item.model_copy(update=update))
        return items

    async def _activity_items(self, refs: builtins.list[str]) -> dict[str, Built]:
        result = await self.session.execute(
            self._select()
            .where(Activity.id.in_([uuid.UUID(r) for r in refs]))
            .execution_options(include_deleted=True)
        )
        items: dict[str, Built] = {}
        for out in map(self._out, result.all()):
            item = TimelineItem(
                kind="activity",
                id=str(out.id),
                at=out.occurred_at,
                lead_id=out.lead_id,
                actor_name=out.created_by_name,
                activity=out,
            )
            items[item.id] = (item, None)
        return items

    async def _stage_items(self, refs: builtins.list[str]) -> dict[str, Built]:
        result = await self.session.execute(
            select(LeadStageHistory, LostReason)
            .outerjoin(LostReason, LostReason.id == LeadStageHistory.lost_reason_id)
            .where(LeadStageHistory.id.in_([uuid.UUID(r) for r in refs]))
            .execution_options(include_deleted=True)
        )
        items: dict[str, Built] = {}
        for history, reason in result.all():
            item = TimelineItem(
                kind="stage",
                id=str(history.id),
                at=history.changed_at,
                lead_id=history.lead_id,
                actor_name=None,
                stage=StageEvent(
                    from_stage=history.from_stage,
                    to_stage=history.to_stage,
                    seconds_in_prev_stage=history.seconds_in_prev_stage,
                    lost_reason=LostReasonBrief.model_validate(reason) if reason else None,
                    note=history.note,
                    is_system=history.is_system,
                ),
            )
            items[item.id] = (item, history.changed_by_id)
        return items

    async def _visit_items(self, refs: builtins.list[str]) -> dict[str, Built]:
        result = await self.session.execute(
            VisitService.select_out()
            .add_columns(SiteVisit.created_by_id)
            .where(SiteVisit.id.in_([uuid.UUID(r) for r in refs]))
        )
        items: dict[str, Built] = {}
        for row in result.all():
            visit = VisitService.out(row[:-1])
            item = TimelineItem(
                kind="visit",
                id=str(visit.id),
                at=visit.scheduled_at,
                lead_id=visit.lead_id,
                actor_name=None,
                visit=visit,
            )
            items[item.id] = (item, row[-1])
        return items

    async def _change_items(self, refs: builtins.list[str]) -> dict[str, Built]:
        logs = await self.session.scalars(
            select(AuditLog).where(AuditLog.id.in_([int(r) for r in refs]))
        )
        items: dict[str, Built] = {}
        for log in logs:
            fields = [f for f in (log.changed_fields or []) if f in TRACKED_FIELDS]
            item = TimelineItem(
                kind="change",
                id=str(log.id),
                at=log.occurred_at,
                lead_id=log.entity_id,
                actor_name=None,
                change=ChangeEvent(
                    fields=fields,
                    before={k: v for k, v in (log.before or {}).items() if k in fields},
                    after={k: v for k, v in (log.after or {}).items() if k in fields},
                ),
            )
            items[item.id] = (item, log.actor_user_id)
        return items


# A timeline entry and the user whose name it still needs.
Built = tuple[TimelineItem, uuid.UUID | None]


def _with_names(change: ChangeEvent, names: dict[uuid.UUID, str]) -> ChangeEvent:
    def name(value: Any) -> str | None:
        return names.get(uuid.UUID(value)) if value else None

    return change.model_copy(
        update={
            "assigned_from_name": name(change.before.get("assigned_to_id")),
            "assigned_to_name": name(change.after.get("assigned_to_id")),
        }
    )
