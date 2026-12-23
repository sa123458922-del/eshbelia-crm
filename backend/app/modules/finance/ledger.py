"""The allocation engine: what each payment paid for, and everything that follows from it.

Shared by the payment endpoints, contract signing (the reservation deposit) and the daily
overdue job. Callers lock in the sales order (lead → unit → contract, see
:func:`lock_contract_chain`) before touching a contract's money, so two payments on one
contract are applied one after the other and the fully-paid → sold move is race-free.

After any change call :meth:`Ledger.refresh`: it brings installment statuses, late penalties,
the broker commission's eligibility and ``contracts.fully_paid_at`` (and with it the unit's
``sold`` status) up to date.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import cairo_today, utcnow
from app.core.errors import ErrorCode, NotFound
from app.modules.brokers.commissions import sync_commission
from app.modules.finance.models import (
    ChargeKind,
    ChargeStatus,
    ChequeStatus,
    ContractCharge,
    Installment,
    InstallmentStatus,
    Payment,
    PaymentAllocation,
    PaymentKind,
    PaymentPlan,
)
from app.modules.finance.penalties import Policy, accrual_start, compute
from app.modules.inventory.models import Unit, UnitStatus
from app.modules.leads.models import Lead
from app.modules.sales.core import lock_unit, occupy
from app.modules.sales.models import Contract, ContractStatus
from app.modules.settings.service import SettingsService

ZERO = Decimal(0)
CLOSED_INSTALLMENT = (InstallmentStatus.WAIVED, InstallmentStatus.CANCELLED)
# Contracts whose schedule is live: payments can be taken and penalties accrue.
LIVE_CONTRACT = (ContractStatus.SIGNED, ContractStatus.CANCELLATION_PENDING)


def installment_status(inst: Installment, today: date, grace_days: int) -> InstallmentStatus:
    if inst.status in CLOSED_INSTALLMENT:
        return inst.status
    if inst.paid_amount >= inst.amount:
        return InstallmentStatus.PAID
    if today > inst.due_date + timedelta(days=grace_days):
        return InstallmentStatus.OVERDUE
    if inst.paid_amount > 0:
        return InstallmentStatus.PARTIALLY_PAID
    return InstallmentStatus.PENDING


def charge_status(charge: ContractCharge) -> ChargeStatus:
    if charge.status is ChargeStatus.CANCELLED:
        return ChargeStatus.CANCELLED
    if charge.outstanding > 0:
        return ChargeStatus.OPEN
    if charge.waived_amount > 0 and charge.paid_amount == 0:
        return ChargeStatus.WAIVED
    return ChargeStatus.PAID


def counts(payment: Payment) -> bool:
    """Money we actually hold: not a bounced cheque."""
    return payment.cheque_status is not ChequeStatus.BOUNCED


async def lock_contract_chain(
    session: AsyncSession, contract_id: uuid.UUID, *, nowait: bool = True
) -> tuple[Contract, Unit, Lead]:
    """Lock lead → unit → contract, the order every sale operation uses."""
    found = await session.scalar(select(Contract).where(Contract.id == contract_id))
    if found is None:
        raise NotFound("Contract not found", code=ErrorCode.CONTRACT_NOT_FOUND)
    lead = await session.scalar(
        select(Lead)
        .where(Lead.id == found.lead_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert lead is not None
    if nowait:
        unit = await lock_unit(session, found.unit_id)
    else:
        unit = (
            await session.scalars(
                select(Unit)
                .where(Unit.id == found.unit_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).one()
    contract = (
        await session.scalars(
            select(Contract)
            .where(Contract.id == contract_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).one()
    return contract, unit, lead


class Ledger:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.settings = SettingsService(session)

    # ---------------- reading ----------------

    async def plan(self, contract_id: uuid.UUID) -> PaymentPlan | None:
        plan: PaymentPlan | None = await self.session.scalar(
            select(PaymentPlan)
            .where(PaymentPlan.contract_id == contract_id)
            .execution_options(populate_existing=True)
        )
        return plan

    async def installments(
        self, contract_id: uuid.UUID, *, lock: bool = False
    ) -> list[Installment]:
        stmt = (
            select(Installment)
            .where(Installment.contract_id == contract_id)
            .order_by(Installment.due_date, Installment.seq)
            .execution_options(populate_existing=True)
        )
        if lock:
            stmt = stmt.with_for_update()
        return list((await self.session.scalars(stmt)).all())

    async def charges(self, contract_id: uuid.UUID, *, lock: bool = False) -> list[ContractCharge]:
        stmt = (
            select(ContractCharge)
            .where(ContractCharge.contract_id == contract_id)
            .order_by(ContractCharge.due_date, ContractCharge.created_at)
            .execution_options(populate_existing=True)
        )
        if lock:
            stmt = stmt.with_for_update()
        return list((await self.session.scalars(stmt)).all())

    async def net_allocations(
        self, payment_id: uuid.UUID
    ) -> list[tuple[uuid.UUID | None, uuid.UUID | None, Decimal]]:
        """What ``payment_id`` still covers, per installment or charge (net of bounces)."""
        rows = await self.session.execute(
            select(
                PaymentAllocation.installment_id,
                PaymentAllocation.charge_id,
                func.sum(PaymentAllocation.amount),
            )
            .where(PaymentAllocation.payment_id == payment_id)
            .group_by(PaymentAllocation.installment_id, PaymentAllocation.charge_id)
            .having(func.sum(PaymentAllocation.amount) != 0)
        )
        return [(i, c, Decimal(a)) for i, c, a in rows]

    async def allocated_total(self, payment_id: uuid.UUID) -> Decimal:
        value = await self.session.scalar(
            select(func.coalesce(func.sum(PaymentAllocation.amount), 0)).where(
                PaymentAllocation.payment_id == payment_id
            )
        )
        return Decimal(value or 0)

    async def outstanding(self, contract_id: uuid.UUID) -> Decimal:
        """What the client still owes on the schedule and its charges."""
        installments = await self.installments(contract_id)
        charges = await self.charges(contract_id)
        owed = sum(
            (i.outstanding for i in installments if i.status not in CLOSED_INSTALLMENT), ZERO
        )
        return owed + sum((c.outstanding for c in charges if c.status is ChargeStatus.OPEN), ZERO)

    # ---------------- allocating ----------------

    def _add(
        self,
        payment: Payment,
        amount: Decimal,
        on: date,
        *,
        installment: Installment | None = None,
        charge: ContractCharge | None = None,
    ) -> None:
        self.session.add(
            PaymentAllocation(
                payment_id=payment.id,
                installment_id=installment.id if installment else None,
                charge_id=charge.id if charge else None,
                amount=amount,
                allocated_on=on,
            )
        )
        if installment is not None:
            installment.paid_amount += amount
            installment.paid_at = on if installment.paid_amount >= installment.amount else None
            if installment.paid_amount >= installment.amount:
                installment.status = InstallmentStatus.PAID
            elif installment.status is InstallmentStatus.PAID:
                installment.status = InstallmentStatus.PENDING  # refresh() sets the real one
        if charge is not None:
            charge.paid_amount += amount
            charge.status = charge_status(charge)

    async def allocate(self, payment: Payment, contract_id: uuid.UUID, on: date) -> Decimal:
        """Spread what is left of ``payment`` over the contract's open lines, oldest first
        (``allocation_order`` decides whether charges or installments come first). Returns
        the amount allocated; anything beyond what is owed stays on the payment as credit."""
        left = payment.amount - await self.allocated_total(payment.id)
        if left <= 0:
            return ZERO
        installments = [
            i
            for i in await self.installments(contract_id, lock=True)
            if i.status not in CLOSED_INSTALLMENT and i.outstanding > 0
        ]
        charges = [
            c
            for c in await self.charges(contract_id, lock=True)
            if c.status is ChargeStatus.OPEN and c.outstanding > 0
        ]
        order = await self.settings.get("allocation_order")
        targets: Sequence[Installment | ContractCharge] = (
            [*charges, *installments] if order == "penalties_first" else [*installments, *charges]
        )
        allocated = ZERO
        for target in targets:
            if left <= 0:
                break
            part = min(left, target.outstanding)
            if isinstance(target, Installment):
                self._add(payment, part, on, installment=target)
            else:
                self._add(payment, part, on, charge=target)
            left -= part
            allocated += part
        await self.session.flush()
        return allocated

    async def unallocate(self, source: Payment, carrier: Payment, on: date) -> Decimal:
        """Take back what ``source`` paid for, with negative rows on ``carrier`` (the
        reversal, or the bounced cheque itself) dated ``on``."""
        lines = await self.net_allocations(source.id)
        if not lines:
            return ZERO
        installments = {
            i.id: i
            for i in await self.session.scalars(
                select(Installment)
                .where(Installment.id.in_([i for i, _, _ in lines if i]))
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        }
        charges = {
            c.id: c
            for c in await self.session.scalars(
                select(ContractCharge)
                .where(ContractCharge.id.in_([c for _, c, _ in lines if c]))
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        }
        total = ZERO
        for installment_id, charge_id, amount in lines:
            if installment_id is not None:
                self._add(carrier, -amount, on, installment=installments[installment_id])
            else:
                assert charge_id is not None
                self._add(carrier, -amount, on, charge=charges[charge_id])
            total += amount
        await self.session.flush()
        return total

    # ---------------- keeping derived state right ----------------

    async def recompute_penalties(
        self,
        contract: Contract,
        plan: PaymentPlan,
        installments: Sequence[Installment],
        as_of: date,
    ) -> int:
        """Recompute every late penalty of the contract from its payment history. A waiver
        or a payment already made is never undone: the amount can't drop below them."""
        policy = Policy.from_json(plan.penalty_policy)
        if policy is None:
            return 0
        candidates = [
            i for i in installments
            if i.status not in CLOSED_INSTALLMENT and accrual_start(i.due_date, policy) <= as_of
        ]  # fmt: skip
        if not candidates:
            return 0
        history: dict[uuid.UUID, list[tuple[date, Decimal]]] = defaultdict(list)
        rows = await self.session.execute(
            select(
                PaymentAllocation.installment_id,
                PaymentAllocation.allocated_on,
                PaymentAllocation.amount,
            ).where(PaymentAllocation.installment_id.in_([i.id for i in candidates]))
        )
        for installment_id, on, amount in rows:
            if installment_id is not None:
                history[installment_id].append((on, Decimal(amount)))
        existing = {
            c.installment_id: c
            for c in await self.charges(contract.id, lock=True)
            if c.kind is ChargeKind.LATE_PENALTY
        }
        changed = 0
        for inst in candidates:
            amount = compute(inst.amount, inst.due_date, history[inst.id], policy, as_of)
            charge = existing.get(inst.id)
            if charge is None:
                if amount <= 0:
                    continue
                charge = ContractCharge(
                    contract_id=contract.id,
                    kind=ChargeKind.LATE_PENALTY,
                    installment_id=inst.id,
                    due_date=accrual_start(inst.due_date, policy),
                    amount=amount,
                    paid_amount=ZERO,
                    waived_amount=ZERO,
                    status=ChargeStatus.OPEN,
                    description=f"#{inst.seq}",
                )
                self.session.add(charge)
                changed += 1
            else:
                amount = max(amount, charge.paid_amount + charge.waived_amount)
                if charge.amount != amount:
                    charge.amount = amount
                    changed += 1
            charge.accrued_through = as_of
            new_status = charge_status(charge)
            if charge.status is not new_status:
                charge.status = new_status
        await self.session.flush()
        return changed

    async def refresh(
        self,
        contract: Contract,
        unit: Unit | None,
        lead: Lead | None,
        *,
        today: date | None = None,
        now: datetime | None = None,
    ) -> int:
        """Statuses, penalties and fully-paid, as of ``today`` (Cairo); returns how many
        penalties changed. ``unit`` and
        ``lead`` must be locked when a fully-paid change is possible (pass None from the
        overdue job, which only ever adds debt and so can't make a contract fully paid)."""
        now = now or utcnow()
        today = today or cairo_today(now)
        plan = await self.plan(contract.id)
        if plan is None or contract.status not in LIVE_CONTRACT:
            return 0
        installments = await self.installments(contract.id, lock=True)
        grace = int(await self.settings.get("overdue_grace_days"))
        for inst in installments:
            status = installment_status(inst, today, grace)
            if inst.status is not status:
                inst.status = status
        await self.session.flush()
        changed = await self.recompute_penalties(contract, plan, installments, today)
        await sync_commission(self.session, contract)  # pending <-> eligible (phase 7)
        if unit is not None and lead is not None:
            await self._fully_paid(contract, unit, lead, installments, now)
        return changed

    async def _fully_paid(
        self,
        contract: Contract,
        unit: Unit,
        lead: Lead,
        installments: Sequence[Installment],
        now: datetime,
    ) -> None:
        """Sold = every installment paid (or waived) (change 6). A reversal that reopens a
        balance moves the unit back to contracted. Delivered (phase 8) wins over both."""
        live = [i for i in installments if i.status is not InstallmentStatus.CANCELLED]
        done = bool(live) and all(
            i.status in (InstallmentStatus.PAID, InstallmentStatus.WAIVED) for i in live
        )
        if done == (contract.fully_paid_at is not None):
            return
        contract.fully_paid_at = now if done else None
        if contract.handed_over_at is not None or contract.status is not ContractStatus.SIGNED:
            await self.session.flush()
            return
        await occupy(
            self.session, unit, UnitStatus.SOLD if done else UnitStatus.CONTRACTED, lead,
            contact_id=contract.contact_id, reservation_id=contract.reservation_id,
            contract_id=contract.id,
        )  # fmt: skip


def is_reversal_target(payment: Payment) -> bool:
    return payment.kind in (PaymentKind.RECEIPT, PaymentKind.REFUND)
