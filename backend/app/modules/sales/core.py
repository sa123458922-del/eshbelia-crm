"""Building blocks every sale operation shares (PLAN.md §2.4).

Lock order, to keep deadlocks out: lead → unit → hold / reservation / contract. Request
handlers take the unit with ``NOWAIT`` (a busy unit answers 409 UNIT_LOCKED at once rather than
queueing clicks); the expiry job takes everything with ``SKIP LOCKED`` and never waits.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Principal
from app.core.clock import to_cairo
from app.core.errors import Conflict, ErrorCode, NotFound
from app.modules.inventory.models import Unit, UnitStatus
from app.modules.leads.models import Lead
from app.modules.sales.models import NumberSequence, UnitOccupancy
from app.modules.settings.registry import DiscountLimits
from app.modules.settings.service import SettingsService

LOCK_NOT_AVAILABLE = "55P03"
PCT_STEP = Decimal("0.0001")


async def lock_unit(session: AsyncSession, unit_id: uuid.UUID) -> Unit:
    """``SELECT … FOR UPDATE NOWAIT`` on the unit (layer 1 against double booking)."""
    stmt = (
        select(Unit)
        .where(Unit.id == unit_id)
        .with_for_update(nowait=True)
        .execution_options(populate_existing=True)
    )
    try:
        unit = (await session.execute(stmt)).scalar_one_or_none()
    except OperationalError as exc:
        if getattr(exc.orig, "sqlstate", None) == LOCK_NOT_AVAILABLE:
            raise Conflict(
                "Someone else is working on this unit right now. Try again in a moment.",
                code=ErrorCode.UNIT_LOCKED,
                extra={"unit_id": str(unit_id), "reason": "busy"},
            ) from exc
        raise
    if unit is None:
        raise NotFound("Unit not found", code=ErrorCode.UNIT_NOT_FOUND)
    return unit


def unit_taken(unit: Unit) -> Conflict:
    return Conflict(
        "This unit isn't available",
        code=ErrorCode.UNIT_NOT_AVAILABLE,
        extra={"unit_id": str(unit.id), "status": unit.status.value},
    )


def ensure_priced(unit: Unit) -> Decimal:
    if unit.total_price is None or unit.total_price <= 0:
        raise Conflict(
            "This unit has no price yet. Activate a price list for its project first.",
            code=ErrorCode.UNIT_NOT_PRICED,
            extra={"unit_id": str(unit.id)},
        )
    return unit.total_price


async def occupancy(
    session: AsyncSession, unit_id: uuid.UUID, *, lock: bool = False
) -> UnitOccupancy | None:
    stmt = select(UnitOccupancy).where(UnitOccupancy.unit_id == unit_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    row: UnitOccupancy | None = await session.scalar(stmt)
    return row


async def occupy(
    session: AsyncSession,
    unit: Unit,
    stage: UnitStatus,
    lead: Lead,
    *,
    contact_id: uuid.UUID | None = None,
    hold_id: uuid.UUID | None = None,
    reservation_id: uuid.UUID | None = None,
    contract_id: uuid.UUID | None = None,
) -> UnitOccupancy:
    """Insert or move the unit's occupancy row; the trigger updates ``units.status``."""
    row = await occupancy(session, unit.id, lock=True)
    if row is None:
        row = UnitOccupancy(unit_id=unit.id)
        session.add(row)
    row.stage = stage
    row.lead_id = lead.id
    row.contact_id = contact_id or lead.contact_id
    row.hold_id = hold_id
    row.reservation_id = reservation_id
    row.contract_id = contract_id
    await session.flush()
    await session.refresh(unit, attribute_names=["status"])
    return row


async def vacate(session: AsyncSession, unit: Unit) -> None:
    """Free the unit (it becomes available, or owner_share for a land owner's unit)."""
    await session.execute(delete(UnitOccupancy).where(UnitOccupancy.unit_id == unit.id))
    await session.flush()
    await session.refresh(unit, attribute_names=["status"])


async def next_number(
    session: AsyncSession, kind: Literal["R", "C", "P", "T"], at: datetime
) -> str:
    """``ESH-R-2026-000001`` (R reservation, C contract, P payment receipt, T transfer):
    gapless per kind and Cairo year (the counter row stays locked until the transaction ends, and a
    rollback gives the number back)."""
    year = to_cairo(at).year
    stmt = (
        pg_insert(NumberSequence)
        .values(kind=kind, year=year, last_value=1)
        .on_conflict_do_update(
            index_elements=["kind", "year"],
            set_={"last_value": NumberSequence.last_value + 1},
        )
        .returning(NumberSequence.last_value)
    )
    value = (await session.execute(stmt)).scalar_one()
    return f"ESH-{kind}-{year}-{value:06d}"


def discount_pct(discount: Decimal, list_price: Decimal) -> Decimal:
    """Same rounding as the ``contracts.discount_pct`` generated column."""
    if list_price <= 0:
        return Decimal(0)
    return (discount * 100 / list_price).quantize(PCT_STEP, rounding=ROUND_HALF_UP)


async def discount_limit(session: AsyncSession, principal: Principal) -> Decimal:
    limits = await SettingsService(session).get("discount_limits")
    assert isinstance(limits, DiscountLimits)
    return limits.for_role(principal.role)
