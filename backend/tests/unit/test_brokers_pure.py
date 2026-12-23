"""Commission arithmetic (Phase 7)."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast

from app.modules.brokers.commissions import base_for, collected_pct, commission_amount
from app.modules.brokers.models import CommissionBasis

D = Decimal


def test_amount_is_rounded_half_up_to_the_piastre() -> None:
    assert commission_amount(D("1200000"), D("3")) == D("36000.00")
    assert commission_amount(D("1234567.89"), D("2.5")) == D("30864.20")
    assert commission_amount(D("1000.10"), D("0.05")) == D("0.50")
    assert commission_amount(D("1200000"), D("0")) == D("0.00")


def test_collected_share_of_the_price() -> None:
    assert collected_pct(D("120000"), D("1200000")) == D("10.0000")
    assert collected_pct(D("1"), D("3")) == D("33.3333")
    assert collected_pct(D("5"), D("0")) == D("0")


def test_base_follows_the_basis() -> None:
    contract = cast(Any, SimpleNamespace(list_price=D("1200000"), net_price=D("1100000")))
    assert base_for(contract, CommissionBasis.LIST_PRICE) == D("1200000")
    assert base_for(contract, CommissionBasis.NET_PRICE) == D("1100000")
