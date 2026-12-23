"""Demo holds, reservations, contracts and their money for the seeded leads (phases 5-6).

Built through the real sales and finance services, so locks, occupancy, numbering, lead
stages, the discount approval, allocations and penalties behave exactly as in the app:

- a hold an agent placed this morning
- an active reservation (deposit paid last week, recorded as a receipt)
- a contract signed four months ago from a reservation, on the quarterly plan: the down
  payment is paid, the first quarterly installment is overdue (with a late penalty) and a
  cheque for the next one is waiting to clear
- a draft whose discount is above the agent's limit, waiting in the manager's inbox, with
  the monthly plan chosen
- a direct cash contract signed by a manager and paid in full (the unit is sold)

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
from app.modules.finance.ledger import Ledger
from app.modules.finance.models import PaymentMethod
from app.modules.finance.schemas import PaymentCreate, PlanSet
from app.modules.finance.service import FinanceService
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
from scripts.seed_finance import CASH, MONTHLY, QUARTERLY, seed_plan_templates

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


async def seed_sales(session: AsyncSession) -> None:  # noqa: PLR0915 - one demo story, in order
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
    money = FinanceService(session)
    templates = await seed_plan_templates(session)
    cashier = next((u for u in users.values() if u.role is Role.FINANCE), None)
    now = utcnow()
    taken: set[uuid.UUID] = set()

    def who(lead: Lead) -> Principal:
        user = users[lead.assigned_to_id] if lead.assigned_to_id else manager
        set_actor(session, Actor(user_id=user.id, role=user.role.value))
        return _principal(user)

    def as_finance() -> Principal:
        user = cashier or manager
        assert user is not None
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

    # 3. Reserved, contracted and signed four months ago on the quarterly plan.
    unit = await unit_for(signed)
    principal = who(signed)
    reservation = await sales.create_reservation(
        principal,
        ReservationCreate(
            unit_id=unit.id,
            lead_id=signed.id,
            deposit_amount=Decimal(150_000),
            deposit_method="bank_transfer",
            deposit_reference="NBE-778201",
            receipt_number="RC-1002",
            reserved_at=now - timedelta(days=130),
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
            contract_date=(now - timedelta(days=125)).date(),
        ),
    )
    await money.set_plan(
        principal, contract.id,
        PlanSet(version=contract.version, template_id=templates[QUARTERLY].id,
                start_date=contract.contract_date),
    )  # fmt: skip
    await sales.sign_contract(
        principal,
        contract.id,
        ContractSign(version=contract.version, signed_at=now - timedelta(days=125)),
    )
    first, _, third, *_ = await Ledger(session).installments(contract.id)
    if first.outstanding > 0:
        await money.record_payment(
            as_finance(), contract.id,
            PaymentCreate(amount=first.outstanding, method=PaymentMethod.BANK_TRANSFER,
                          bank_reference="NBE-781455", paid_on=contract.contract_date
                          + timedelta(days=2)),
        )  # fmt: skip
    # The first quarterly installment is left unpaid (overdue, with a penalty); a cheque
    # for the next one waits to clear.
    await money.record_payment(
        as_finance(), contract.id,
        PaymentCreate(amount=third.amount, method=PaymentMethod.CHEQUE, cheque_number="004512",
                      cheque_bank="بنك مصر", cheque_due_date=third.due_date),
    )  # fmt: skip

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
    draft = await sales.create_contract(
        principal,
        ContractCreate(
            reservation_id=reservation.id,
            discount_amount=(reservation.unit_price_snapshot * Decimal("0.04")).quantize(
                Decimal(1000)
            ),
        ),
    )
    await money.set_plan(
        principal, draft.id,
        PlanSet(version=draft.version, template_id=templates[MONTHLY].id,
                start_date=now.date() + timedelta(days=7)),
    )  # fmt: skip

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
    await money.set_plan(
        principal, contract.id,
        PlanSet(version=contract.version, template_id=templates[CASH].id,
                start_date=contract.contract_date),
    )  # fmt: skip
    await sales.sign_contract(principal, contract.id, ContractSign(version=contract.version))
    owed = await Ledger(session).outstanding(contract.id)
    await money.record_payment(
        as_finance(), contract.id,
        PaymentCreate(amount=owed, method=PaymentMethod.BANK_TRANSFER,
                      bank_reference="CIB-550213"),
    )  # fmt: skip

    await session.commit()
    log.info("seed_sales", holds=1, reservations=3, contracts=3, payments=5)
