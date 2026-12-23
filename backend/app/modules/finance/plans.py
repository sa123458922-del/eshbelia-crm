"""A contract's payment plan: chosen on the draft, frozen at signing.

The sales service calls in here (and never the other way round): ``refresh_draft_plan`` when
the price changes, ``sign_problem`` before signing and ``on_signed`` right after, which copies
the late-penalty policy onto the plan and puts the reservation deposit towards the first
installments.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ErrorCode, NotFound, ValidationFailed
from app.modules.finance.ledger import Ledger
from app.modules.finance.models import (
    Installment,
    InstallmentKind,
    Payment,
    PaymentPlan,
    PaymentPlanTemplate,
    PaymentPlanTemplateItem,
    PlanType,
)
from app.modules.finance.schedule import (
    ItemShape,
    Line,
    ScheduleError,
    TemplateShape,
    generate,
    share,
)
from app.modules.inventory.models import Unit
from app.modules.leads.models import Lead
from app.modules.sales.models import Contract, Reservation
from app.modules.settings.service import SettingsService


def _invalid(message: str, field: str | None = None) -> ValidationFailed:
    extra = {"reason": message} | ({"field": field} if field else {})
    return ValidationFailed(
        f"This payment plan can't be used: {message}", code=ErrorCode.PLAN_INVALID, extra=extra
    )


async def template_items(
    session: AsyncSession, template_id: uuid.UUID
) -> list[PaymentPlanTemplateItem]:
    rows = await session.scalars(
        select(PaymentPlanTemplateItem)
        .where(PaymentPlanTemplateItem.template_id == template_id)
        .order_by(PaymentPlanTemplateItem.seq)
    )
    return list(rows.all())


def shape(template: PaymentPlanTemplate, items: list[PaymentPlanTemplateItem]) -> TemplateShape:
    return TemplateShape(
        plan_type=template.plan_type,
        down_payment_pct=template.down_payment_pct,
        installments_count=template.installments_count,
        frequency=template.frequency,
        first_due_offset_months=template.first_due_offset_months,
        maintenance_due_offset_months=template.maintenance_due_offset_months,
        items=tuple(
            ItemShape(i.kind, i.pct, i.offset_months, i.label_ar, i.label_en) for i in items
        ),
    )


def snapshot(template: PaymentPlanTemplate, items: list[PaymentPlanTemplateItem]) -> dict[str, Any]:
    """The template as it was when used, so editing it later never changes a contract."""
    return {
        "id": str(template.id),
        "name_ar": template.name_ar,
        "name_en": template.name_en,
        "plan_type": template.plan_type.value,
        "down_payment_pct": str(template.down_payment_pct),
        "installments_count": template.installments_count,
        "frequency": template.frequency.value if template.frequency else None,
        "first_due_offset_months": template.first_due_offset_months,
        "maintenance_deposit_pct": str(template.maintenance_deposit_pct),
        "maintenance_due_offset_months": template.maintenance_due_offset_months,
        "items": [
            {"seq": i.seq, "kind": i.kind.value, "pct": str(i.pct),
             "offset_months": i.offset_months, "label_ar": i.label_ar}
            for i in items
        ],
    }  # fmt: skip


async def usable_template(
    session: AsyncSession, template_id: uuid.UUID, project_id: uuid.UUID
) -> PaymentPlanTemplate:
    template = await session.get(PaymentPlanTemplate, template_id)
    if (
        template is None
        or template.deleted_at is not None
        or not template.is_active
        or template.project_id not in (None, project_id)
    ):
        raise NotFound(
            "This payment plan isn't offered for this project",
            code=ErrorCode.PLAN_TEMPLATE_NOT_FOUND,
        )
    return template


def maintenance_for(contract: Contract, template: PaymentPlanTemplate | None) -> Decimal:
    """The contract's own maintenance deposit, or the template's share of the net price
    when the contract has none."""
    if contract.maintenance_deposit > 0 or template is None:
        return contract.maintenance_deposit
    if template.maintenance_deposit_pct <= 0:
        return Decimal(0)
    return share(contract.net_price, template.maintenance_deposit_pct)


async def lines_from_template(
    session: AsyncSession, contract: Contract, template: PaymentPlanTemplate, start: date
) -> tuple[list[Line], list[PaymentPlanTemplateItem], Decimal]:
    items = await template_items(session, template.id)
    maintenance = maintenance_for(contract, template)
    try:
        lines = generate(shape(template, items), contract.net_price, maintenance, start)
    except ScheduleError as exc:
        raise _invalid(str(exc)) from exc
    return lines, items, maintenance


def explicit_lines(
    contract: Contract, given: list[tuple[InstallmentKind, date, Decimal, str | None]]
) -> list[Line]:
    total = contract.net_price + contract.maintenance_deposit
    if sum((amount for _, _, amount, _ in given), Decimal(0)) != total:
        raise _invalid(f"the lines must add up to {total}", "lines")
    ordered = sorted(enumerate(given), key=lambda pair: (pair[1][1], pair[0]))
    return [
        Line(seq=n + 1, kind=kind, due_date=due, amount=amount, label=label)
        for n, (_, (kind, due, amount, label)) in enumerate(ordered)
    ]


async def store(
    session: AsyncSession,
    contract: Contract,
    lines: list[Line],
    start: date,
    template: PaymentPlanTemplate | None,
    template_snapshot: dict[str, Any] | None,
) -> PaymentPlan:
    """Create or replace the draft plan. Draft installments can't have payments yet, so
    they are deleted outright rather than soft-deleted."""
    plan = await Ledger(session).plan(contract.id)
    if plan is None:
        plan = PaymentPlan(contract_id=contract.id)
        session.add(plan)
    else:
        await session.execute(
            delete(Installment)
            .where(Installment.payment_plan_id == plan.id)
            .execution_options(synchronize_session=False)
        )
    plan.template_id = template.id if template else None
    plan.plan_type = template.plan_type if template else PlanType.CUSTOM
    plan.template_snapshot = template_snapshot
    plan.total_amount = sum((line.amount for line in lines), Decimal(0))
    plan.start_date = start
    await session.flush()
    for line in lines:
        session.add(
            Installment(
                payment_plan_id=plan.id,
                contract_id=contract.id,
                seq=line.seq,
                kind=line.kind,
                label=line.label,
                due_date=line.due_date,
                amount=line.amount,
            )
        )
    await session.flush()
    return plan


async def refresh_draft_plan(session: AsyncSession, contract: Contract) -> None:
    """The net price or maintenance changed on a draft: rebuild a template plan from the
    same start date. A plan typed line by line is left as it is; signing then asks for it
    to be fixed (PLAN_OUT_OF_DATE)."""
    plan = await Ledger(session).plan(contract.id)
    if plan is None or plan.template_id is None:
        return
    template = await session.get(PaymentPlanTemplate, plan.template_id)
    if template is None:  # pragma: no cover - templates are only soft-deleted
        return
    items = await template_items(session, template.id)
    try:
        lines = generate(
            shape(template, items), contract.net_price, contract.maintenance_deposit,
            plan.start_date,
        )  # fmt: skip
    except ScheduleError:
        return
    await store(session, contract, lines, plan.start_date, template, plan.template_snapshot)


async def sign_problem(session: AsyncSession, contract: Contract) -> str | None:
    plan = await Ledger(session).plan(contract.id)
    if plan is None:
        return ErrorCode.PLAN_REQUIRED.value
    if plan.total_amount != contract.net_price + contract.maintenance_deposit:
        return ErrorCode.PLAN_OUT_OF_DATE.value
    return None


async def on_signed(session: AsyncSession, contract: Contract, unit: Unit, lead: Lead) -> None:
    """Freeze the plan: copy the penalty policy in force, then put the reservation
    deposit towards the first installments (dated the day it was paid)."""
    ledger = Ledger(session)
    plan = await ledger.plan(contract.id)
    assert plan is not None  # sign_problem() ran first
    policy = await SettingsService(session).for_project("late_penalty", contract.project_id)
    plan.penalty_policy = policy.model_dump(mode="json")
    await session.flush()  # the ledger reloads the plan (populate_existing) below
    if contract.reservation_id is not None:
        reservation = await session.get(Reservation, contract.reservation_id)
        deposit = (
            await session.get(Payment, reservation.deposit_payment_id)
            if reservation is not None and reservation.deposit_payment_id is not None
            else None
        )
        if deposit is not None and deposit.reversal_of_id is None:
            deposit.contract_id = contract.id
            await session.flush()
            reversed_already = await session.scalar(
                select(Payment.id).where(Payment.reversal_of_id == deposit.id)
            )
            if reversed_already is None:
                await ledger.allocate(deposit, contract.id, deposit.paid_on)
    await ledger.refresh(contract, unit, lead)
