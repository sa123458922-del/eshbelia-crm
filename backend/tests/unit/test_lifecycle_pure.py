"""Deduction, refund and transfer-fee arithmetic (Phase 8)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.modules.lifecycle.service import pct_of, split_refund, transfer_fee
from app.modules.settings.registry import TransferFee

D = Decimal


@pytest.mark.parametrize(
    ("total", "pct", "penalty", "refund"),
    [
        (D("300000"), D("10"), D("30000.00"), D("270000.00")),
        (D("300000"), D("0"), D("0.00"), D("300000")),
        (D("300000"), D("100"), D("300000.00"), D("0.00")),
        (D("0"), D("10"), D("0.00"), D("0.00")),
        (D("100000.01"), D("33.33"), D("33330.00"), D("66670.01")),
    ],
)
def test_split_refund_always_adds_up(
    total: Decimal, pct: Decimal, penalty: Decimal, refund: Decimal
) -> None:
    got_penalty, got_refund = split_refund(total, pct)
    assert (got_penalty, got_refund) == (penalty, refund)
    assert got_penalty + got_refund == total


def test_pct_of() -> None:
    assert pct_of(D("15000"), D("300000")) == D("5.00")
    assert pct_of(D("1"), D("3")) == D("33.33")
    assert pct_of(D("5"), D("0")) == D("0")


def test_transfer_fee_modes() -> None:
    assert transfer_fee(TransferFee(mode="pct", value=D("2")), D("1200000")) == D("24000.00")
    assert transfer_fee(TransferFee(mode="pct", value=D("1.5")), D("999999.99")) == D("15000.00")
    assert transfer_fee(TransferFee(mode="fixed", value=D("25000")), D("1200000")) == D("25000.00")
