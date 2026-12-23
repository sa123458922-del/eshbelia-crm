"""Schedule generator and late-penalty maths (no database)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.modules.finance.models import Frequency, InstallmentKind, PlanType
from app.modules.finance.penalties import Policy, accrual_start, compute
from app.modules.finance.schedule import (
    ItemShape,
    ScheduleError,
    TemplateShape,
    add_months,
    generate,
)

D = Decimal


# ---------------- schedule ----------------


def test_add_months_clamps_to_month_end() -> None:
    assert add_months(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert add_months(date(2028, 1, 31), 1) == date(2028, 2, 29)
    assert add_months(date(2027, 11, 15), 3) == date(2028, 2, 15)
    assert add_months(date(2027, 5, 10), 0) == date(2027, 5, 10)


def test_cash_plan_is_one_line_plus_maintenance() -> None:
    lines = generate(
        TemplateShape(PlanType.CASH, maintenance_due_offset_months=24),
        D("1000000"),
        D("50000"),
        date(2027, 1, 10),
    )
    assert [(ln.kind, ln.amount, ln.due_date) for ln in lines] == [
        (InstallmentKind.DOWN_PAYMENT, D("1000000.00"), date(2027, 1, 10)),
        (InstallmentKind.MAINTENANCE, D("50000.00"), date(2029, 1, 10)),
    ]
    assert [ln.seq for ln in lines] == [1, 2]


def test_installments_split_evenly_with_remainder_on_last() -> None:
    template = TemplateShape(
        PlanType.INSTALLMENTS,
        down_payment_pct=D(10),
        installments_count=3,
        frequency=Frequency.QUARTERLY,
        first_due_offset_months=3,
    )
    lines = generate(template, D("1000000.50"), D(0), date(2027, 1, 31))
    assert lines[0].kind is InstallmentKind.DOWN_PAYMENT
    assert lines[0].amount == D(100000)  # whole pounds, half up
    assert [ln.amount for ln in lines[1:]] == [D(300000), D(300000), D("300000.50")]
    assert [ln.due_date for ln in lines[1:]] == [
        date(2027, 4, 30),
        date(2027, 7, 31),
        date(2027, 10, 31),
    ]
    assert sum(ln.amount for ln in lines) == D("1000000.50")


def test_zero_down_payment_skips_the_line() -> None:
    template = TemplateShape(
        PlanType.INSTALLMENTS, installments_count=2, frequency=Frequency.ANNUAL
    )
    lines = generate(template, D(1000), D(0), date(2027, 1, 1))
    assert [ln.kind for ln in lines] == [InstallmentKind.INSTALLMENT] * 2
    assert [ln.seq for ln in lines] == [1, 2]


def test_maintenance_sorts_among_installments_by_due_date() -> None:
    template = TemplateShape(
        PlanType.INSTALLMENTS,
        down_payment_pct=D(20),
        installments_count=4,
        frequency=Frequency.SEMI_ANNUAL,
        first_due_offset_months=6,
        maintenance_due_offset_months=12,
    )
    lines = generate(template, D(100000), D(5000), date(2027, 1, 1))
    kinds = [ln.kind for ln in lines]
    # Installments at 6, 12 (then maintenance at 12, added later), 18, 24 months.
    assert kinds.index(InstallmentKind.MAINTENANCE) == 3
    assert [ln.seq for ln in lines] == list(range(1, 7))
    assert sum(ln.amount for ln in lines) == D(105000)


def test_custom_plan_uses_shares_and_labels() -> None:
    template = TemplateShape(
        PlanType.CUSTOM,
        items=(
            ItemShape(InstallmentKind.DELIVERY, D(30), 24, "عند الاستلام"),
            ItemShape(InstallmentKind.DOWN_PAYMENT, D("33.3333"), 0, "مقدم"),
            ItemShape(InstallmentKind.INSTALLMENT, D("36.6667"), 12),
        ),
    )
    lines = generate(template, D(999999), D(0), date(2027, 3, 1))
    assert [ln.kind for ln in lines] == [
        InstallmentKind.DOWN_PAYMENT,
        InstallmentKind.INSTALLMENT,
        InstallmentKind.DELIVERY,
    ]
    assert lines[0].label == "مقدم"
    assert sum(ln.amount for ln in lines) == D(999999)


@pytest.mark.parametrize(
    ("template", "message"),
    [
        (TemplateShape(PlanType.INSTALLMENTS, installments_count=0), "count"),
        (
            TemplateShape(
                PlanType.INSTALLMENTS,
                down_payment_pct=D(100),
                installments_count=2,
                frequency=Frequency.MONTHLY,
            ),
            "under 100",
        ),
        (TemplateShape(PlanType.CUSTOM), "needs lines"),
        (
            TemplateShape(
                PlanType.CUSTOM, items=(ItemShape(InstallmentKind.DOWN_PAYMENT, D(90), 0),)
            ),
            "add up",
        ),
    ],
)
def test_invalid_templates(template: TemplateShape, message: str) -> None:
    with pytest.raises(ScheduleError, match=message):
        generate(template, D(1000), D(0), date(2027, 1, 1))


def test_invalid_amounts() -> None:
    cash = TemplateShape(PlanType.CASH)
    with pytest.raises(ScheduleError):
        generate(cash, D(0), D(0), date(2027, 1, 1))
    with pytest.raises(ScheduleError):
        generate(cash, D(10), D(-1), date(2027, 1, 1))


# ---------------- penalties ----------------

POLICY = Policy(mode="pct", rate=D(3), period="month", grace_days=10, cap_pct_of_installment=D(10))
DUE = date(2027, 1, 1)


def test_nothing_during_grace() -> None:
    assert accrual_start(DUE, POLICY) == date(2027, 1, 12)
    assert compute(D(30000), DUE, [], POLICY, date(2027, 1, 11)) == 0


def test_pct_per_month_accrues_daily() -> None:
    # 3% a month on 30,000 = 900 a month = 30 a day; 10 days from 12 Jan to 21 Jan.
    assert compute(D(30000), DUE, [], POLICY, date(2027, 1, 21)) == D("300.00")


def test_partial_payment_lowers_the_daily_charge() -> None:
    allocations = [(date(2027, 1, 16), D(15000))]
    # 12-15 Jan: 4 days at 30; 16-21 Jan: 6 days at 15 (payment counts on its own day).
    assert compute(D(30000), DUE, allocations, POLICY, date(2027, 1, 21)) == D("210.00")


def test_payments_before_accrual_count_and_full_payment_stops_it() -> None:
    allocations = [(date(2027, 1, 5), D(10000)), (date(2027, 1, 14), D(20000))]
    # 12-13 Jan on 20,000 = 20 a day; paid in full on the 14th.
    assert compute(D(30000), DUE, allocations, POLICY, date(2027, 3, 1)) == D("40.00")


def test_reversal_reopens_the_balance() -> None:
    allocations = [(date(2027, 1, 2), D(30000)), (date(2027, 1, 20), D(-30000))]
    # Paid early, the cheque bounced on the 20th: 20-24 Jan on 30,000 = 5 days at 30.
    assert compute(D(30000), DUE, allocations, POLICY, date(2027, 1, 24)) == D("150.00")


def test_cap_limits_the_penalty() -> None:
    assert compute(D(30000), DUE, [], POLICY, DUE + timedelta(days=400)) == D("3000.00")
    uncapped = Policy(mode="pct", rate=D(3), period="month", grace_days=10,
                      cap_pct_of_installment=None)  # fmt: skip
    assert compute(D(30000), DUE, [], uncapped, date(2027, 4, 30)) > D(3000)


def test_fixed_per_day_and_per_month() -> None:
    daily = Policy(mode="fixed", rate=D(50), period="day", grace_days=0,
                   cap_pct_of_installment=None)  # fmt: skip
    assert compute(D(1000), DUE, [], daily, date(2027, 1, 4)) == D("150.00")
    monthly = Policy(mode="fixed", rate=D(100), period="month", grace_days=0,
                     cap_pct_of_installment=None)  # fmt: skip
    assert compute(D(1000), DUE, [], monthly, date(2027, 1, 31)) == D("100.00")


def test_zero_rate_or_amount_is_nothing() -> None:
    free = Policy(mode="pct", rate=D(0))
    assert compute(D(1000), DUE, [], free, date(2028, 1, 1)) == 0
    assert compute(D(0), DUE, [], POLICY, date(2028, 1, 1)) == 0


def test_policy_from_json() -> None:
    assert Policy.from_json(None) is None
    policy = Policy.from_json(
        {"mode": "fixed", "rate": "25", "period": "day", "grace_days": 3,
         "cap_pct_of_installment": None}
    )  # fmt: skip
    assert policy == Policy("fixed", D(25), "day", 3, None)
    assert policy.daily(D(100)) == D(25)
