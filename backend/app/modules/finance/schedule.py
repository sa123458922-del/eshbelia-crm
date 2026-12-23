"""Turn a plan template into a list of installments: a pure function, no database.

Amounts are whole pounds except where the remainder lands: every share is rounded and the
last line of the price gets whatever is left, so the lines always add up to exactly
``net_price + maintenance``. Due dates move by calendar months from the start date, clamped
to the end of shorter months (31 Jan + 1 month = 28/29 Feb).
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from app.modules.finance.models import Frequency, InstallmentKind, PlanType

POUND = Decimal(1)
CENT = Decimal("0.01")
HUNDRED = Decimal(100)


class ScheduleError(ValueError):
    """The template can't produce a schedule (shares don't add up, nothing to pay...)."""


@dataclass(frozen=True, slots=True)
class ItemShape:
    kind: InstallmentKind
    pct: Decimal
    offset_months: int
    label_ar: str | None = None
    label_en: str | None = None


@dataclass(frozen=True, slots=True)
class TemplateShape:
    plan_type: PlanType
    down_payment_pct: Decimal = Decimal(0)
    installments_count: int = 0
    frequency: Frequency | None = None
    first_due_offset_months: int = 1
    maintenance_due_offset_months: int = 0
    items: tuple[ItemShape, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class Line:
    seq: int
    kind: InstallmentKind
    due_date: date
    amount: Decimal
    label: str | None = None


def add_months(start: date, months: int) -> date:
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def share(total: Decimal, pct: Decimal) -> Decimal:
    """``pct`` % of ``total`` in whole pounds (half up), written with piastres."""
    return (total * pct / HUNDRED).quantize(POUND, rounding=ROUND_HALF_UP).quantize(CENT)


def _split_equal(total: Decimal, count: int) -> list[Decimal]:
    """``count`` equal whole-pound parts; the last one takes the remainder (pounds and
    piastres), so the parts add up to ``total`` exactly."""
    base = (total / count).quantize(POUND, rounding=ROUND_DOWN).quantize(CENT)
    parts = [base] * (count - 1)
    parts.append(total - base * (count - 1))
    return parts


Row = tuple[date, InstallmentKind, Decimal, "str | None"]


def _installment_rows(template: TemplateShape, net_price: Decimal, start: date) -> list[Row]:
    if template.installments_count < 1 or template.frequency is None:
        raise ScheduleError("an installment plan needs a count and a frequency")
    if not Decimal(0) <= template.down_payment_pct < HUNDRED:
        raise ScheduleError("the down payment must be under 100%")
    down = share(net_price, template.down_payment_pct)
    rows: list[Row] = [(start, InstallmentKind.DOWN_PAYMENT, down, None)]
    step = template.frequency.months
    for i, amount in enumerate(_split_equal(net_price - down, template.installments_count)):
        due = add_months(start, template.first_due_offset_months + i * step)
        rows.append((due, InstallmentKind.INSTALLMENT, amount, None))
    return rows


def _custom_rows(template: TemplateShape, net_price: Decimal, start: date) -> list[Row]:
    if not template.items:
        raise ScheduleError("a custom plan needs lines")
    total_pct = sum((item.pct for item in template.items), Decimal(0))
    if total_pct != HUNDRED:
        raise ScheduleError(f"the lines add up to {total_pct}%, not 100%")
    items = sorted(template.items, key=lambda it: it.offset_months)
    rows: list[Row] = []
    allotted = Decimal(0)
    for index, item in enumerate(items):
        last = index == len(items) - 1
        amount = net_price - allotted if last else share(net_price, item.pct)
        allotted += amount
        rows.append((add_months(start, item.offset_months), item.kind, amount, item.label_ar))
    return rows


def generate(
    template: TemplateShape, net_price: Decimal, maintenance: Decimal, start: date
) -> list[Line]:
    net_price = net_price.quantize(CENT)
    maintenance = maintenance.quantize(CENT)
    if net_price <= 0:
        raise ScheduleError("nothing to schedule")
    if maintenance < 0:
        raise ScheduleError("maintenance can't be negative")
    if template.plan_type is PlanType.CASH:
        rows: list[Row] = [(start, InstallmentKind.DOWN_PAYMENT, net_price, None)]
    elif template.plan_type is PlanType.INSTALLMENTS:
        rows = _installment_rows(template, net_price, start)
    else:
        rows = _custom_rows(template, net_price, start)
    if maintenance > 0:
        due = add_months(start, template.maintenance_due_offset_months)
        rows.append((due, InstallmentKind.MAINTENANCE, maintenance, None))
    # Python's sort is stable: lines due the same day keep the order they were added in.
    ordered = sorted((r for r in rows if r[2] > 0), key=lambda r: r[0])
    lines = [
        Line(seq=i + 1, kind=kind, due_date=due, amount=amount, label=label)
        for i, (due, kind, amount, label) in enumerate(ordered)
    ]
    if sum((line.amount for line in lines), Decimal(0)) != net_price + maintenance:
        raise ScheduleError("internal: the lines don't add up")  # pragma: no cover
    return lines
