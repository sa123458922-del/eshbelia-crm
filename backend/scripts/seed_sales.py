"""Demo holds, reservations and contracts for the seeded leads (phase 5).

Built through the real sales services, so locks, occupancy, numbering, lead stages and the
discount approval behave exactly as in the app:

- a hold an agent placed this morning
- an active reservation (deposit paid last week)
- a contract signed from a reservation (the lead is won)
- a draft whose discount is above the agent's limit, waiting in the manager's inbox
- a direct cash contract signed by a manager

Idempotent: skipped once any reservation or contract exists.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Principal
from app.core.clock import utcnow
from app.core.logging import get_logger
from app.core.permissions import Role, permissions_for
from app.db.audit import Actor, set_actor
from app.modules.inventory.models import Unit, UnitStatus
from app.modules.leads.models import Lead, LeadStage
from app.modules.sales.models import Contract, Reservation
from app.modules.sales.schemas import (
    ContractCreate,
    ContractSign,
    HoldCreate,
    ReservationCreate,
)
from app.modules.sales.service import SalesService
from app.modules.users.models import User

log = get_logger(__name__)


def _principal(user: User) -> Principal:
    return Principal(user=user, permissions=permissions_for(user.role))


async def _free_unit(session: AsyncSession, project_id: uuid.UUID, taken: set[uuid.UUID]) -> Unit:
    units = await session.scalars(
        select(Unit)
        .where(
            Unit.project_id == project_id,
            Unit.status == UnitStatus.AVAILABLE,
            Unit.total_price.is_not(None),
        )
        .order_by(Unit.code)
    )
    unit = next(u for u in units if u.id not in taken)
    taken.add(unit.id)
    return unit


async def seed_sales(session: AsyncSession) -> None:
    started = await session.scalar(select(func.count(Reservation.id))) or await session.scalar(
        select(func.count(Contract.id))
    )
    if started:
        log.info("seed_sales", skipped="sales exist")
        return
    users = {u.id: u for u in await session.scalars(select(User))}
    manager = next((u for u in users.values() if u.role is Role.SALES_MANAGER), None)
    leads = list(
        await session.scalars(
            select(Lead)
            .where(
                Lead.stage.in_([LeadStage.NEGOTIATION, LeadStage.SITE_VISIT]),
                Lead.interest_project_id.is_not(None),
                Lead.assigned_to_id.is_not(None),
            )
            .order_by(Lead.stage.desc(), Lead.created_at)
        )
    )
    if manager is None or len(leads) < 5:
        log.warning("seed_sales", skipped="needs the seeded staff and leads")
        return

    sales = SalesService(session)
    now = utcnow()
    taken: set[uuid.UUID] = set()

    def who(lead: Lead) -> Principal:
        user = users[lead.assigned_to_id] if lead.assigned_to_id else manager
        set_actor(session, Actor(user_id=user.id, role=user.role.value))
        return _principal(user)

    async def unit_for(lead: Lead) -> Unit:
        assert lead.interest_project_id is not None
        return await _free_unit(session, lead.interest_project_id, taken)

    held, reserved, signed, pending, cash = leads[:5]

    # 1. A hold placed this morning.
    unit = await unit_for(held)
    await sales.create_hold(who(held), HoldCreate(unit_id=unit.id, lead_id=held.id))

    # 2. An active reservation from last week.
    unit = await unit_for(reserved)
    await sales.create_reservation(
        who(reserved),
        ReservationCreate(
            unit_id=unit.id,
            lead_id=reserved.id,
            deposit_amount=Decimal(100_000),
            receipt_number="RC-1001",
            reserved_at=now - timedelta(days=6),
        ),
    )

    # 3. Reserved, then contracted and signed.
    unit = await unit_for(signed)
    principal = who(signed)
    reservation = await sales.create_reservation(
        principal,
        ReservationCreate(
            unit_id=unit.id,
            lead_id=signed.id,
            deposit_amount=Decimal(150_000),
            receipt_number="RC-1002",
            reserved_at=now - timedelta(days=12),
        ),
    )
    discount = (reservation.unit_price_snapshot * Decimal("0.015")).quantize(Decimal(1000))
    contract = await sales.create_contract(
        principal,
        ContractCreate(
            reservation_id=reservation.id,
            discount_amount=discount,
            maintenance_deposit=(reservation.unit_price_snapshot * Decimal("0.05")).quantize(
                Decimal(1000)
            ),
            contract_date=(now - timedelta(days=3)).date(),
        ),
    )
    await sales.sign_contract(
        principal,
        contract.id,
        ContractSign(version=contract.version, signed_at=now - timedelta(days=3)),
    )

    # 4. A draft with 4% off, over an agent's 2%: waits for the manager.
    unit = await unit_for(pending)
    principal = who(pending)
    reservation = await sales.create_reservation(
        principal,
        ReservationCreate(
            unit_id=unit.id,
            lead_id=pending.id,
            deposit_amount=Decimal(50_000),
            receipt_number="RC-1003",
            reserved_at=now - timedelta(days=2),
        ),
    )
    await sales.create_contract(
        principal,
        ContractCreate(
            reservation_id=reservation.id,
            discount_amount=(reservation.unit_price_snapshot * Decimal("0.04")).quantize(
                Decimal(1000)
            ),
        ),
    )

    # 5. A cash deal without a reservation, signed by a manager.
    unit = await unit_for(cash)
    set_actor(session, Actor(user_id=manager.id, role=manager.role.value))
    lead = await session.get(Lead, cash.id)
    assert lead is not None
    if lead.assigned_to_id != manager.id and manager.team_id != lead.team_id:
        principal = who(cash)
    else:
        principal = _principal(manager)
    contract = await sales.create_contract(
        principal, ContractCreate(lead_id=cash.id, unit_id=unit.id)
    )
    await sales.sign_contract(principal, contract.id, ContractSign(version=contract.version))

    await session.commit()
    log.info("seed_sales", holds=1, reservations=3, contracts=3)
