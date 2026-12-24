"""Ending holds and reservations whose time is up (beat job, every minute).

Rows are taken with ``SKIP LOCKED`` all the way down (hold or reservation → unit → lead), so
the job never waits on a person who is converting the same hold right now; whatever it skips,
the next run picks up.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.modules.inventory.models import Unit
from app.modules.leads.models import Lead
from app.modules.notifications.catalog import Kind
from app.modules.notifications.events import about_lead
from app.modules.sales.models import HoldStatus, Reservation, ReservationStatus, UnitHold
from app.modules.sales.service import SalesService

log = get_logger(__name__)
BATCH = 200


@dataclass(frozen=True, slots=True)
class ExpiryResult:
    holds: int
    reservations: int


async def _lock_unit_and_lead(
    session: AsyncSession, unit_id: object, lead_id: object
) -> tuple[Unit, Lead] | None:
    unit = await session.scalar(
        select(Unit)
        .where(Unit.id == unit_id)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    if unit is None:
        return None
    lead = await session.scalar(
        select(Lead)
        .where(Lead.id == lead_id)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    return None if lead is None else (unit, lead)


async def expire_due(session: AsyncSession, now: datetime) -> ExpiryResult:
    """End what expired by ``now``; commits once at the end."""
    sales = SalesService(session)
    holds = 0
    due_holds = await session.scalars(
        select(UnitHold)
        .where(UnitHold.status == HoldStatus.ACTIVE, UnitHold.expires_at <= now)
        .order_by(UnitHold.expires_at)
        .limit(BATCH)
        .with_for_update(skip_locked=True)
    )
    for hold in due_holds.all():
        locked = await _lock_unit_and_lead(session, hold.unit_id, hold.lead_id)
        if locked is None:
            continue
        unit, lead = locked
        await sales.end_hold(hold, unit, lead, HoldStatus.EXPIRED, "expired")
        await about_lead(
            session, Kind.HOLD_EXPIRED, lead.id, to=(lead.assigned_to_id, hold.held_by_id),
            unit_id=unit.id,
        )  # fmt: skip
        holds += 1

    reservations = 0
    due_reservations = await session.scalars(
        select(Reservation)
        .where(Reservation.status == ReservationStatus.ACTIVE, Reservation.expires_at <= now)
        .order_by(Reservation.expires_at)
        .limit(BATCH)
        .with_for_update(skip_locked=True)
    )
    for reservation in due_reservations.all():
        locked = await _lock_unit_and_lead(session, reservation.unit_id, reservation.lead_id)
        if locked is None:
            continue
        unit, lead = locked
        await sales.end_reservation(reservation, unit, lead, ReservationStatus.EXPIRED, None, None)
        await about_lead(
            session, Kind.RESERVATION_EXPIRED, lead.id,
            to=(lead.assigned_to_id, reservation.created_by_id), unit_id=unit.id,
            reservation=reservation.reservation_number,
        )  # fmt: skip
        reservations += 1

    await session.commit()
    if holds or reservations:
        log.info("sales_expired", holds=holds, reservations=reservations)
    return ExpiryResult(holds=holds, reservations=reservations)
