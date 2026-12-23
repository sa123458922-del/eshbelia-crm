"""Late-payment penalty on one installment: a pure function of its payment history.

The overdue job recomputes every penalty from scratch each day instead of adding to it, so
running it twice, late, or after a payment was back-dated gives the same answer. The rules
(PLAN.md §2.5, change 3):

* Nothing accrues during the grace period: the first penalty day is ``due + grace_days + 1``.
* Each day after that the penalty grows with the balance still unpaid at the end of the day:
  ``pct`` mode charges ``rate`` % of that balance per period, ``fixed`` mode ``rate`` pounds
  per period while anything is unpaid. A month counts as 30 days, so a monthly rate accrues
  1/30 a day.
* It stops on the day the installment is paid in full, and never exceeds
  ``cap_pct_of_installment`` % of the installment.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

CENT = Decimal("0.01")
HUNDRED = Decimal(100)
MONTH_DAYS = Decimal(30)


@dataclass(frozen=True, slots=True)
class Policy:
    mode: str = "pct"
    rate: Decimal = Decimal("1.5")
    period: str = "month"
    grace_days: int = 15
    cap_pct_of_installment: Decimal | None = Decimal(10)

    @classmethod
    def from_json(cls, data: Mapping[str, Any] | None) -> Policy | None:
        if not data:
            return None
        cap = data.get("cap_pct_of_installment")
        return cls(
            mode=str(data.get("mode", "pct")),
            rate=Decimal(str(data.get("rate", "0"))),
            period=str(data.get("period", "month")),
            grace_days=int(data.get("grace_days", 0)),
            cap_pct_of_installment=None if cap is None else Decimal(str(cap)),
        )

    def daily(self, balance: Decimal) -> Decimal:
        per_period = balance * self.rate / HUNDRED if self.mode == "pct" else self.rate
        return per_period / MONTH_DAYS if self.period == "month" else per_period


def accrual_start(due: date, policy: Policy) -> date:
    return due + timedelta(days=policy.grace_days + 1)


def compute(
    amount: Decimal,
    due: date,
    allocations: Iterable[tuple[date, Decimal]],
    policy: Policy,
    as_of: date,
) -> Decimal:
    """The penalty earned through ``as_of`` (inclusive), in pounds and piastres.

    ``allocations`` are the installment's (day, signed amount) rows: payments are positive,
    reversals and bounced cheques negative, so the balance can grow again after a reversal.
    """
    start = accrual_start(due, policy)
    if as_of < start or amount <= 0 or policy.rate <= 0:
        return Decimal(0)
    # The balance changes only on allocation days: walk the segments between them.
    changes: dict[date, Decimal] = {}
    paid_before = Decimal(0)
    for day, value in allocations:
        if day < start:
            paid_before += value
        elif day <= as_of:
            changes[day] = changes.get(day, Decimal(0)) + value
    balance = amount - paid_before
    total = Decimal(0)
    cursor = start
    for day in [*sorted(changes), as_of + timedelta(days=1)]:
        # The balance at the end of ``day`` already includes that day's payments, so the
        # segment [cursor, day) runs on the current balance and ``day`` itself on the new one.
        if day > cursor and balance > 0:
            total += policy.daily(balance) * (day - cursor).days
        cursor = max(cursor, day)
        balance -= changes.get(day, Decimal(0))
    if policy.cap_pct_of_installment is not None:
        total = min(total, amount * policy.cap_pct_of_installment / HUNDRED)
    return total.quantize(CENT, rounding=ROUND_HALF_UP)
