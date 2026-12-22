"""Demo pipeline for the seeded leads (phase 4).

Each lead walks from ``new`` to its demo stage over its demo age, leaving what a real
agent would: an unanswered call, the call that reached the client, a WhatsApp with the
price list, a completed site visit, a negotiation meeting. Two leads end lost with a
reason. On top: visits booked for the next days and follow-up tasks (one overdue), so
the board, the timeline and the reminder job have something to show.

Called by ``seed_leads`` with the leads it created; times are backdated directly
(the services would stamp "now").
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.audit import Actor, set_actor
from app.modules.activities.models import Activity, ActivityType, CallOutcome, Direction, Priority
from app.modules.leads.models import Lead, LeadStage
from app.modules.pipeline.models import LeadStageHistory, LostReason, SiteVisit, VisitStatus
from app.modules.pipeline.stages import FUNNEL

CAIRO = ZoneInfo("Africa/Cairo")
G = LeadStage


@dataclass(frozen=True)
class Walk:
    lead_id: uuid.UUID
    stage: LeadStage
    days_ago: int
    lost: str | None = None
    agent: str | None = None


def _path(walk: Walk) -> list[LeadStage]:
    if walk.stage is G.LOST:
        # Priced out after talking it through; or never answered at all.
        return [G.CONTACTED, G.QUALIFIED, G.LOST] if walk.lost == "price_too_high" else [G.LOST]
    return list(FUNNEL[1 : FUNNEL.index(walk.stage) + 1])


def _cairo(day: datetime, hour: int, minute: int = 0) -> datetime:
    local = datetime.combine(day.astimezone(CAIRO).date(), time(hour, minute), CAIRO)
    return local.astimezone(ZoneInfo("UTC"))


class _Seeder:
    def __init__(self, session: AsyncSession, reasons: dict[str, uuid.UUID]) -> None:
        self.session = session
        self.reasons = reasons

    def activity(self, lead: Lead, owner: uuid.UUID | None, at: datetime, **fields: object) -> None:
        self.session.add(
            Activity(
                lead_id=lead.id,
                contact_id=lead.contact_id,
                occurred_at=at,
                created_at=at,
                created_by_id=owner,
                updated_by_id=owner,
                **fields,
            )
        )
        talked = fields.get("type") in (
            ActivityType.CALL,
            ActivityType.WHATSAPP,
            ActivityType.MEETING,
        )
        if talked and (lead.last_activity_at is None or lead.last_activity_at < at):
            lead.last_activity_at = at

    def step(self, lead: Lead, owner: uuid.UUID | None, stage: LeadStage, at: datetime) -> None:
        """What happens on the way into ``stage``."""
        if stage is G.CONTACTED:
            self.activity(
                lead,
                owner,
                at - timedelta(minutes=10),
                type=ActivityType.CALL,
                direction=Direction.OUTBOUND,
                call_outcome=CallOutcome.ANSWERED,
                duration_sec=260,
                body="عرّفته بالمشروع ونظام السداد، وطلب الأسعار على واتساب",
            )
        elif stage is G.QUALIFIED:
            self.activity(
                lead,
                owner,
                at - timedelta(minutes=30),
                type=ActivityType.WHATSAPP,
                direction=Direction.OUTBOUND,
                body="أرسلت قائمة الأسعار ومخططات الشقق المتاحة",
            )
        elif stage is G.SITE_VISIT and lead.interest_project_id and owner:
            self.session.add(
                SiteVisit(
                    lead_id=lead.id,
                    project_id=lead.interest_project_id,
                    agent_id=owner,
                    scheduled_at=at - timedelta(hours=1),
                    duration_min=60,
                    status=VisitStatus.COMPLETED,
                    closed_at=at,
                    outcome_notes="أعجبه الدور الثالث بحري، ويسأل عن خصم الكاش",
                    reminder_24h_sent_at=at - timedelta(days=1),
                    reminder_1h_sent_at=at - timedelta(hours=2),
                    created_at=at - timedelta(days=2),
                    created_by_id=owner,
                    updated_by_id=owner,
                )
            )
            lead.last_activity_at = max(lead.last_activity_at or at, at)
        elif stage is G.NEGOTIATION:
            self.activity(
                lead,
                owner,
                at - timedelta(hours=1),
                type=ActivityType.MEETING,
                direction=Direction.INBOUND,
                subject="اجتماع في مكتب المبيعات",
                body="طلب خصم ٥٪ مقابل دفع ٥٠٪ مقدم؛ رفعت الطلب لمدير المبيعات",
                duration_sec=2700,
            )

    async def walk(self, walk: Walk, now: datetime) -> Lead | None:
        lead = await self.session.get(Lead, walk.lead_id)
        if lead is None:
            return None
        created_at = now - timedelta(days=walk.days_ago, hours=(walk.days_ago * 7) % 11)
        lead.created_at = created_at
        owner = lead.assigned_to_id
        if lead.inquiry_count == 1:
            lead.last_inquiry_at = created_at
        await self.session.execute(
            update(LeadStageHistory)
            .where(LeadStageHistory.lead_id == lead.id, LeadStageHistory.from_stage.is_(None))
            .values(changed_at=created_at)
        )
        first_inquiry = await self.session.scalar(
            select(Activity)
            .where(Activity.lead_id == lead.id, Activity.type == ActivityType.INQUIRY)
            .order_by(Activity.occurred_at)
            .limit(1)
        )
        if first_inquiry is not None:
            first_inquiry.occurred_at = first_inquiry.created_at = created_at

        if walk.days_ago >= 5 and walk.stage is not G.NEW and owner:
            self.activity(
                lead,
                owner,
                created_at + timedelta(minutes=40),
                type=ActivityType.CALL,
                direction=Direction.OUTBOUND,
                call_outcome=CallOutcome.NO_ANSWER,
            )

        path = _path(walk)
        span = timedelta(days=max(walk.days_ago // 3, 0), hours=3)
        previous = created_at
        for i, stage in enumerate(path, start=1):
            at = created_at + span * i / len(path)
            self.step(lead, owner, stage, at)
            reason = self.reasons.get(walk.lost or "") if stage is G.LOST else None
            self.session.add(
                LeadStageHistory(
                    lead_id=lead.id,
                    from_stage=lead.stage,
                    to_stage=stage,
                    changed_by_id=owner,
                    changed_at=at,
                    seconds_in_prev_stage=int((at - previous).total_seconds()),
                    lost_reason_id=reason,
                )
            )
            lead.stage, lead.stage_changed_at, previous = stage, at, at
            if stage is G.LOST:
                lead.lost_reason_id = reason
                lead.lost_notes = (
                    "ميزانيته لا تتجاوز ٩٠٠ ألف" if walk.lost == "price_too_high" else None
                )
        if not path:
            lead.stage_changed_at = created_at
        return lead

    def upcoming(self, leads: list[Lead], now: datetime) -> None:
        """Visits booked for the coming days and follow-up tasks."""
        qualified = [
            lead
            for lead in leads
            if lead.stage is G.QUALIFIED and lead.interest_project_id and lead.assigned_to_id
        ]
        for lead, (days, hour) in zip(qualified, [(1, 11), (2, 17), (3, 12)], strict=False):
            assert lead.assigned_to_id is not None
            assert lead.interest_project_id is not None
            self.session.add(
                SiteVisit(
                    lead_id=lead.id,
                    project_id=lead.interest_project_id,
                    agent_id=lead.assigned_to_id,
                    scheduled_at=_cairo(now + timedelta(days=days), hour),
                    duration_min=60,
                    notes="سيحضر مع زوجته؛ تجهيز شقة نموذجية في الدور الثاني",
                    created_by_id=lead.assigned_to_id,
                    updated_by_id=lead.assigned_to_id,
                )
            )
        contacted = [lead for lead in leads if lead.stage is G.CONTACTED and lead.assigned_to_id]
        due = [
            (now - timedelta(days=1), Priority.HIGH, "اتصال متابعة بعد إرسال الأسعار"),
            (_cairo(now, 15), Priority.NORMAL, "إرسال عرض نظام السداد على ٧ سنوات"),
            (now + timedelta(days=2), Priority.LOW, "تذكيره بموعد افتتاح المرحلة الثانية"),
        ]
        for lead, (when, priority, subject) in zip(contacted, due, strict=False):
            self.session.add(
                Activity(
                    type=ActivityType.TASK,
                    lead_id=lead.id,
                    contact_id=lead.contact_id,
                    subject=subject,
                    assigned_to_id=lead.assigned_to_id,
                    due_at=when,
                    priority=priority,
                    occurred_at=now - timedelta(days=2),
                    created_by_id=lead.assigned_to_id,
                    updated_by_id=lead.assigned_to_id,
                )
            )


async def seed_pipeline(session: AsyncSession, walks: list[Walk], now: datetime) -> None:
    set_actor(session, Actor.system("seed"))
    await session.flush()
    reasons = {
        code: reason_id
        for code, reason_id in (await session.execute(select(LostReason.code, LostReason.id))).all()
        if code
    }
    seeder = _Seeder(session, reasons)
    leads = [lead for walk in walks if (lead := await seeder.walk(walk, now)) is not None]
    seeder.upcoming(leads, now)
    await session.flush()
