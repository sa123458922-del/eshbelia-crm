"""Price arithmetic. Pure functions (no database), unit-tested on their own."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.modules.inventory.models import Finishing, UnitType, UnitView
from app.modules.inventory.schemas import PricingRules

CENT = Decimal("0.01")


class PriceNotPositive(ValueError):
    """The rules produce a zero or negative price for a unit."""


@dataclass(frozen=True, slots=True)
class PricedUnit:
    unit_type: UnitType
    view: UnitView | None
    finishing: Finishing
    floor_level: int
    is_roof: bool
    area_m2: Decimal
    outdoor_area_m2: Decimal


def round_total(amount: Decimal, round_to: int) -> Decimal:
    step = Decimal(round_to)
    return ((amount / step).quantize(Decimal(1), rounding=ROUND_HALF_UP) * step).quantize(CENT)


def price_per_m2(rules: PricingRules, unit: PricedUnit) -> Decimal:
    floor = (
        rules.roof_adjustment if unit.is_roof else rules.floor_adjustments.get(unit.floor_level, 0)
    )
    value = (
        rules.base_price_per_m2
        + Decimal(floor)
        + (rules.view_adjustments.get(unit.view, Decimal(0)) if unit.view else Decimal(0))
        + rules.type_adjustments.get(unit.unit_type, Decimal(0))
        + rules.finishing_adjustments.get(unit.finishing, Decimal(0))
    )
    if value <= 0:
        msg = f"price per m² would be {value}"
        raise PriceNotPositive(msg)
    return value.quantize(CENT)


def total_from_rate(
    rate: Decimal, unit: PricedUnit, *, outdoor_rate: Decimal, round_to: int
) -> Decimal:
    total = round_total(rate * unit.area_m2 + outdoor_rate * unit.outdoor_area_m2, round_to)
    if total <= 0:
        msg = f"total would be {total}"
        raise PriceNotPositive(msg)
    return total


def rate_from_total(total: Decimal, unit: PricedUnit, *, outdoor_rate: Decimal) -> Decimal:
    """Price per m² implied by a total set by hand (garden/roof area at its own rate)."""
    built = total - outdoor_rate * unit.outdoor_area_m2
    if built <= 0:
        msg = "total doesn't cover the garden/roof area at the outdoor rate"
        raise PriceNotPositive(msg)
    return (built / unit.area_m2).quantize(CENT, rounding=ROUND_HALF_UP)


def price_unit(rules: PricingRules, unit: PricedUnit) -> tuple[Decimal, Decimal]:
    """(price per m², total) for one unit under ``rules``."""
    rate = price_per_m2(rules, unit)
    total = total_from_rate(
        rate, unit, outdoor_rate=rules.outdoor_price_per_m2, round_to=rules.round_to
    )
    return rate, total
