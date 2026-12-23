"""Demo contract lifecycle (phase 8), built through the real services:

- a contract signed two months ago and transferred (تنازل) to a new buyer last week, with
  the transfer fee still open on the statement
- a contract cancelled at the client's request: the director approved it with the default
  deduction, and Finance has refunded part of it by cheque (the rest is still owed)
- the fully paid cash unit handed over (delivered), and its owner now asking to transfer it
  (a request waiting in the director's inbox)

Idempotent: skipped once any cancellation or transfer exists.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Principal
from app.core.clock import cairo_today, utcnow
from app.core.logging import get_logger
from app.core.permissions import Role, permissions_for
from app.db.audit import Actor, set_actor
from app.modules.contacts.schemas import ContactCreate, PhoneIn
from app.modules.contacts.service import ContactService
from app.modules.finance.ledger import Ledger
from app.modules.finance.models import PaymentMethod
from app.modules.finance.schemas import PaymentCreate, PlanSet
from app.modules.finance.service import FinanceService
from app.modules.inventory.models import Unit, UnitStatus
from app.modules.leads.models import Lead, LeadStage
from app.modules.lifecycle.models import CancellationReason, ContractCancellation, ContractTransfer
from app.modules.lifecycle.schemas import (
    CancellationApprove,
    CancellationRefundCreate,
    CancellationRequest,
    HandoverCreate,
    TransferDecision,
    TransferRequest,
)
from app.modules.lifecycle.service import LifecycleService
from app.modules.sales.models import Contract, ContractStatus, Reservation, UnitHold
from app.modules.sales.schemas import ContractCreate, ContractSign, PartyIn
from app.modules.sales.service import SalesService
from app.modules.users.models import User
from scripts.seed_finance import QUARTERLY, seed_plan_templates

log = get_logger(__name__)


def _principal(user: User) -> Principal:
    return Principal(user=user, permissions=permissions_for(user.role))


def _as(session: AsyncSession, user: User) -> Principal:
    set_actor(session, Actor(user_id=user.id, role=user.role.value))
    return _principal(user)


async def _free_leads(session: AsyncSession, n: int) -> list[Lead]:
    """Open, assigned, non-broker leads with no hold, reservation or contract yet."""
    busy = [exists().where(model.lead_id == Lead.id) for model in (UnitHold, Reservation, Contract)]
    rows = await session.scalars(
        select(Lead)
        .where(
            Lead.stage.in_([LeadStage.NEGOTIATION, LeadStage.SITE_VISIT, LeadStage.QUALIFIED]),
            Lead.interest_project_id.is_not(None),
            Lead.assigned_to_id.is_not(None),
            Lead.broker_company_id.is_(None),
            *(~b for b in busy),
        )
        .order_by(Lead.stage.desc(), Lead.created_at)
        .limit(n)
    )
    return list(rows)


async def _signed_contract(
    session: AsyncSession, seller: User, cashier: User, lead: Lead, signed_on: date
) -> Contract:
    """Signed ``signed_on`` on the quarterly plan, with the down payment paid that day."""
    assert lead.interest_project_id is not None
    unit = await session.scalar(
        select(Unit)
        .where(
            Unit.project_id == lead.interest_project_id,
            Unit.status == UnitStatus.AVAILABLE,
            Unit.total_price.is_not(None),
        )
        .order_by(Unit.code.desc())
        .limit(1)
    )
    assert unit is not None, "no free unit"
    sales, money = SalesService(session), FinanceService(session)
    templates = await seed_plan_templates(session)
    principal = _as(session, seller)
    contract = await sales.create_contract(
        principal, ContractCreate(lead_id=lead.id, unit_id=unit.id, contract_date=signed_on)
    )
    await money.set_plan(
        principal, contract.id,
        PlanSet(version=contract.version, template_id=templates[QUARTERLY].id,
                start_date=signed_on),
    )  # fmt: skip
    signed_at = utcnow() - timedelta(days=(cairo_today() - signed_on).days)
    await sales.sign_contract(
        principal, contract.id, ContractSign(version=contract.version, signed_at=signed_at)
    )
    first = (await Ledger(session).installments(contract.id))[0]
    await money.record_payment(
        _as(session, cashier), contract.id,
        PaymentCreate(amount=first.amount - first.paid_amount, paid_on=signed_on,
                      method=PaymentMethod.BANK_TRANSFER, bank_reference="BM-2026-4410"),
    )  # fmt: skip
    return contract


async def _contact(session: AsyncSession, user: User, name: str, phone: str) -> uuid.UUID:
    contact = await ContactService(session).create(
        _as(session, user), ContactCreate(full_name_ar=name, phones=[PhoneIn(phone=phone)])
    )
    return contact.id


async def seed_lifecycle(session: AsyncSession) -> None:
    if await session.scalar(select(ContractCancellation.id).limit(1)) or await session.scalar(
        select(ContractTransfer.id).limit(1)
    ):
        log.info("seed_lifecycle", skipped="lifecycle exists")
        return
    users = list(await session.scalars(select(User).order_by(User.email)))
    director = next((u for u in users if u.role is Role.SALES_DIRECTOR), None)
    cashier = next((u for u in users if u.role is Role.FINANCE), None)
    leads = await _free_leads(session, 2)
    if director is None or cashier is None or len(leads) < 2:
        log.warning("seed_lifecycle", skipped="needs the seeded staff and two free leads")
        return
    by_id = {u.id: u for u in users}
    life = LifecycleService(session)
    today = cairo_today()

    # 1. Signed two months ago, transferred to a new buyer last week.
    seller = by_id[leads[0].assigned_to_id or director.id]
    contract = await _signed_contract(session, seller, cashier, leads[0], today - timedelta(60))
    buyer = await _contact(session, seller, "هشام فؤاد السيد", "01007001122")
    contract = await life.sales.visible_contract(_principal(seller), contract.id)
    transfer = await life.request_transfer(
        _as(session, seller), contract.id,
        TransferRequest(contract_version=contract.version,
                        parties=[PartyIn(contact_id=buyer, share_pct=Decimal(100))],
                        effective_date=today - timedelta(days=7),
                        notes="تنازل لصالح قريب العميل"),
    )  # fmt: skip
    await life.approve_transfer(
        _as(session, director), transfer.id, TransferDecision(version=transfer.version)
    )
    await session.commit()

    # 2. Cancelled at the client's request; part of the refund is paid by cheque.
    seller = by_id[leads[1].assigned_to_id or director.id]
    contract = await _signed_contract(session, seller, cashier, leads[1], today - timedelta(45))
    reason = await session.scalar(
        select(CancellationReason.id).where(CancellationReason.code == "financial_hardship")
    )
    assert reason is not None
    contract = await life.sales.visible_contract(_principal(seller), contract.id)
    cancellation = await life.request_cancellation(
        _as(session, seller), contract.id,
        CancellationRequest(contract_version=contract.version, reason_id=reason,
                            reason_notes="العميل فقد عمله ولا يستطيع استكمال الأقساط"),
    )  # fmt: skip
    cancellation = await life.approve_cancellation(
        _as(session, director), cancellation.id,
        CancellationApprove(version=cancellation.version, notes="يُخصم ١٠٪ حسب العقد"),
    )  # fmt: skip
    half = (cancellation.refund_amount / 2).quantize(Decimal(1000))
    await life.record_refund(
        _as(session, cashier), cancellation.id,
        CancellationRefundCreate(amount=half, method=PaymentMethod.CHEQUE,
                                 cheque_number="00451287", cheque_bank="البنك الأهلي المصري",
                                 notes="الدفعة الأولى من المرتجع"),
    )  # fmt: skip
    await session.commit()

    # 3. The fully paid cash unit is handed over; its owner now asks to transfer it.
    paid = await session.scalar(
        select(Contract)
        .where(Contract.status == ContractStatus.SIGNED, Contract.fully_paid_at.is_not(None))
        .limit(1)
    )
    handed = 0
    if paid is not None:
        await life.handover(
            _as(session, director), paid.id,
            HandoverCreate(contract_version=paid.version, notes="تم تسليم المفاتيح ومحضر الاستلام"),
        )  # fmt: skip
        owner = by_id.get(paid.created_by_id) if paid.created_by_id else None
        owner = owner if owner is not None and owner.role is not Role.FINANCE else director
        new_owner = await _contact(session, owner, "مروة عبد الحميد", "01117002233")
        paid = await life.sales.visible_contract(_principal(owner), paid.id)
        await life.request_transfer(
            _as(session, owner), paid.id,
            TransferRequest(contract_version=paid.version,
                            parties=[PartyIn(contact_id=new_owner, share_pct=Decimal(100))],
                            effective_date=today, notes="بيع الوحدة بعد الاستلام"),
        )  # fmt: skip
        handed = 1
        await session.commit()
    log.info("seed_lifecycle", transfers=1, cancellations=1, handovers=handed)
