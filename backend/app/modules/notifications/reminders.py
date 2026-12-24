"""Time-based notices, sent by Celery beat: things about to end or fall due.

Each record is told about once: the job stamps it (``expiry_notice_at``, ``due_notice_at``)
in the same transaction as the notice, and claims rows with ``SKIP LOCKED`` so two workers
never send the same one. Moving the deadline (extending a reservation, rescheduling a task)
clears the stamp, so the new deadline is reminded again. Stamps are written with plain
UPDATEs: bookkeeping, no version bump and no audit row.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Select, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import cairo_today
from app.modules.activities.models import Activity, ActivityType
from app.modules.finance.ledger import LIVE_CONTRACT
from app.modules.finance.models import Installment, InstallmentStatus
from app.modules.notifications.catalog import EntityType, Kind
from app.modules.notifications.events import task_notice
from app.modules.notifications.facts import contract_facts, lead_facts
from app.modules.notifications.service import Notice, notify
from app.modules.sales.models import (
    Contract,
    HoldStatus,
    Reservation,
    ReservationStatus,
    UnitHold,
)

HOLD_NOTICE = timedelta(hours=2)
RESERVATION_NOTICE = timedelta(days=2)
TASK_NOTICE = timedelta(hours=1)
INSTALLMENT_NOTICE_DAYS = 7
BATCH = 200


@dataclass(slots=True)
class ReminderRun:
    holds: int = 0
    reservations: int = 0
    tasks: int = 0
    installments: int = 0

    @property
    def total(self) -> int:
        return self.holds + self.reservations + self.tasks + self.installments


async def _claim[M](session: AsyncSession, stmt: Select[M]) -> Sequence[M]:
    return (await session.scalars(stmt.limit(BATCH).with_for_update(skip_locked=True))).all()


async def _holds(session: AsyncSession, now: datetime) -> int:
    holds = await _claim(
        session,
        select(UnitHold)
        .where(
            UnitHold.status == HoldStatus.ACTIVE,
            UnitHold.expires_at > now,
            UnitHold.expires_at <= now + HOLD_NOTICE,
            UnitHold.expiry_notice_at.is_(None),
        )
        .order_by(UnitHold.expires_at),
    )
    for hold in holds:
        facts = await lead_facts(session, hold.lead_id, unit_id=hold.unit_id)
        await notify(
            session,
            Notice(
                Kind.HOLD_EXPIRING, EntityType.LEAD, hold.lead_id,
                {**facts.params, "at": hold.expires_at},
                to=(facts.owner_id, hold.held_by_id),
            ),
        )  # fmt: skip
    await _stamp(session, UnitHold, [h.id for h in holds], "expiry_notice_at", now)
    return len(holds)


async def _reservations(session: AsyncSession, now: datetime) -> int:
    reservations = await _claim(
        session,
        select(Reservation)
        .where(
            Reservation.status == ReservationStatus.ACTIVE,
            Reservation.expires_at > now,
            Reservation.expires_at <= now + RESERVATION_NOTICE,
            Reservation.expiry_notice_at.is_(None),
        )
        .order_by(Reservation.expires_at),
    )
    for reservation in reservations:
        facts = await lead_facts(session, reservation.lead_id, unit_id=reservation.unit_id)
        await notify(
            session,
            Notice(
                Kind.RESERVATION_EXPIRING, EntityType.LEAD, reservation.lead_id,
                {**facts.params, "reservation": reservation.reservation_number,
                 "at": reservation.expires_at},
                to=(facts.owner_id, reservation.created_by_id),
            ),
        )  # fmt: skip
    await _stamp(session, Reservation, [r.id for r in reservations], "expiry_notice_at", now)
    return len(reservations)


async def _tasks(session: AsyncSession, now: datetime) -> int:
    tasks = await _claim(
        session,
        select(Activity)
        .where(
            Activity.type == ActivityType.TASK,
            Activity.completed_at.is_(None),
            Activity.assigned_to_id.is_not(None),
            Activity.due_at > now,
            Activity.due_at <= now + TASK_NOTICE,
            Activity.due_notice_at.is_(None),
        )
        .order_by(Activity.due_at),
    )
    for task in tasks:
        await notify(session, task_notice(Kind.TASK_DUE, task))
    await _stamp(session, Activity, [t.id for t in tasks], "due_notice_at", now)
    return len(tasks)


async def _installments(session: AsyncSession, now: datetime) -> int:
    today = cairo_today(now)
    rows = (
        await session.execute(
            select(Installment, Contract)
            .join(Contract, Contract.id == Installment.contract_id)
            .where(
                Contract.status.in_(LIVE_CONTRACT),
                Installment.status.in_(
                    (InstallmentStatus.PENDING, InstallmentStatus.PARTIALLY_PAID)
                ),
                Installment.due_date >= today,
                Installment.due_date <= today + timedelta(days=INSTALLMENT_NOTICE_DAYS),
                Installment.due_notice_at.is_(None),
            )
            .order_by(Installment.due_date)
            .limit(BATCH)
            .with_for_update(of=Installment, skip_locked=True)
        )
    ).all()
    for installment, contract in rows:
        facts = await contract_facts(session, contract)
        await notify(
            session,
            Notice(
                Kind.INSTALLMENT_DUE_SOON, EntityType.CONTRACT, contract.id,
                {**facts.params, "amount": installment.outstanding, "on": installment.due_date},
                to=(facts.owner_id,),
            ),
        )  # fmt: skip
    await _stamp(session, Installment, [i.id for i, _ in rows], "due_notice_at", now)
    return len(rows)


async def _stamp(
    session: AsyncSession, model: Any, ids: list[Any], column: str, now: datetime
) -> None:
    if ids:
        await session.execute(
            update(model)
            .where(model.id.in_(ids))
            .values({column: now})
            .execution_options(synchronize_session=False)
        )


async def send_deadline_reminders(session: AsyncSession, now: datetime) -> ReminderRun:
    """Holds, reservations and tasks about to end or fall due. Commits."""
    run = ReminderRun(
        holds=await _holds(session, now),
        reservations=await _reservations(session, now),
        tasks=await _tasks(session, now),
    )
    await session.commit()
    return run


async def send_installment_reminders(session: AsyncSession, now: datetime) -> ReminderRun:
    """Installments falling due in the coming week (daily). Commits after each batch."""
    run = ReminderRun()
    while True:
        batch = await _installments(session, now)
        await session.commit()
        run.installments += batch
        if batch < BATCH:
            return run
