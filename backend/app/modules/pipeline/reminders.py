"""Site-visit reminders, run by Celery beat every few minutes.

Each scheduled visit gets at most two notices to its agent: about a day before and about
an hour before. A visit booked less than an hour ahead gets only the second. Rows are
claimed with ``FOR UPDATE SKIP LOCKED`` so two workers never send the same reminder, and
rescheduling a visit clears both marks so the new time is reminded again.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.notify import Notice, Notifier
from app.modules.leads.models import Lead
from app.modules.pipeline.models import SiteVisit, VisitStatus

DAY_AHEAD = timedelta(hours=24)
HOUR_AHEAD = timedelta(hours=1)
BATCH = 200


async def send_visit_reminders(session: AsyncSession, notifier: Notifier, now: datetime) -> int:
    """Send the reminders due at ``now``; returns how many were sent. Commits."""
    sent = 0
    rows = (
        await session.execute(
            select(SiteVisit, Lead.contact_id)
            .join(Lead, Lead.id == SiteVisit.lead_id)
            .where(
                SiteVisit.status == VisitStatus.SCHEDULED,
                SiteVisit.scheduled_at > now,
                SiteVisit.scheduled_at <= now + DAY_AHEAD,
                (SiteVisit.reminder_1h_sent_at.is_(None))
                & (
                    SiteVisit.reminder_24h_sent_at.is_(None)
                    | (SiteVisit.scheduled_at <= now + HOUR_AHEAD)
                ),
            )
            .order_by(SiteVisit.scheduled_at)
            .limit(BATCH)
            .with_for_update(of=SiteVisit, skip_locked=True)
        )
    ).all()
    for visit, contact_id in rows:
        within_hour = visit.scheduled_at <= now + HOUR_AHEAD
        await notifier.send(
            Notice(
                "visit.reminder",
                visit.agent_id,
                {
                    "visit_id": str(visit.id),
                    "lead_id": str(visit.lead_id),
                    "contact_id": str(contact_id),
                    "scheduled_at": visit.scheduled_at.isoformat(),
                    "window": "1h" if within_hour else "24h",
                },
            )
        )
        # Bookkeeping, not a business change: no version bump or audit row.
        values = {"reminder_1h_sent_at": now} if within_hour else {}
        if visit.reminder_24h_sent_at is None:
            values["reminder_24h_sent_at"] = now
        await session.execute(
            update(SiteVisit)
            .where(SiteVisit.id == visit.id)
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        sent += 1
    await session.commit()
    return sent
