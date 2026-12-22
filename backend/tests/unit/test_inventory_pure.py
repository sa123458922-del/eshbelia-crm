from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.crypto import DecryptionError, decrypt, encrypt
from app.modules.inventory import layout
from app.modules.inventory.models import Finishing, UnitType, UnitView
from app.modules.inventory.pricing import (
    PricedUnit,
    PriceNotPositive,
    price_unit,
    rate_from_total,
    round_total,
    total_from_rate,
)
from app.modules.inventory.schemas import (
    BulkUnitsCreate,
    ItemUpdate,
    LandOwnerCreate,
    PricingRules,
    ProjectCreate,
    UnitCreate,
)


def _unit(**kw: Any) -> PricedUnit:
    base = PricedUnit(
        unit_type=UnitType.APARTMENT,
        view=None,
        finishing=Finishing.SEMI_FINISHED,
        floor_level=1,
        is_roof=False,
        area_m2=Decimal(120),
        outdoor_area_m2=Decimal(0),
    )
    return replace(base, **kw)


# ---------------- pricing ----------------


def test_round_total_half_up() -> None:
    assert round_total(Decimal("1234500"), 1000) == Decimal("1235000.00")
    assert round_total(Decimal("1234499.99"), 1000) == Decimal("1234000.00")
    assert round_total(Decimal("10.005"), 1) == Decimal("10.00")


def test_price_unit_applies_every_adjustment() -> None:
    rules = PricingRules(
        base_price_per_m2=Decimal(10000),
        outdoor_price_per_m2=Decimal(3000),
        floor_adjustments={1: Decimal(500), 0: Decimal(-200)},
        view_adjustments={UnitView.GARDEN: Decimal(700)},
        type_adjustments={UnitType.DUPLEX: Decimal(1000)},
        finishing_adjustments={Finishing.FULLY_FINISHED: Decimal(2500)},
        round_to=1000,
    )
    rate, total = price_unit(
        rules,
        _unit(
            unit_type=UnitType.DUPLEX,
            view=UnitView.GARDEN,
            finishing=Finishing.FULLY_FINISHED,
            outdoor_area_m2=Decimal(40),
        ),
    )
    assert rate == Decimal("14700.00")
    # 14 700 x 120 + 3 000 x 40 = 1 884 000
    assert total == Decimal("1884000.00")


def test_roof_uses_roof_adjustment_not_floor_table() -> None:
    rules = PricingRules(
        base_price_per_m2=Decimal(10000),
        floor_adjustments={6: Decimal(9999)},
        roof_adjustment=Decimal(-1000),
    )
    rate, _ = price_unit(rules, _unit(floor_level=6, is_roof=True))
    assert rate == Decimal("9000.00")


def test_negative_price_is_refused() -> None:
    rules = PricingRules(base_price_per_m2=Decimal(1000), floor_adjustments={-1: Decimal(-2000)})
    with pytest.raises(PriceNotPositive):
        price_unit(rules, _unit(floor_level=-1))


def test_rate_from_total_takes_out_the_outdoor_area() -> None:
    unit = _unit(area_m2=Decimal(100), outdoor_area_m2=Decimal(50))
    assert rate_from_total(Decimal(1_100_000), unit, outdoor_rate=Decimal(2000)) == Decimal(
        "10000.00"
    )
    with pytest.raises(PriceNotPositive):
        rate_from_total(Decimal(50_000), unit, outdoor_rate=Decimal(2000))
    total = total_from_rate(Decimal(10000), unit, outdoor_rate=Decimal(2000), round_to=1)
    assert total == Decimal("1100000.00")


def test_rules_round_trip_through_json() -> None:
    rules = PricingRules(
        base_price_per_m2=Decimal(12000),
        floor_adjustments={-1: Decimal(-500), 3: Decimal(250)},
        view_adjustments={UnitView.MAIN_ROAD: Decimal(300)},
    )
    again = PricingRules.model_validate(rules.model_dump(mode="json"))
    assert again == rules
    with pytest.raises(ValidationError):
        PricingRules(base_price_per_m2=Decimal(1000), round_to=7)


# ---------------- layout ----------------


@pytest.mark.parametrize(
    ("level", "roof", "ar", "en", "token"),
    [
        (0, False, "الدور الأرضي", "Ground floor", "G"),
        (-1, False, "البدروم", "Basement", "B1"),
        (-2, False, "البدروم 2", "Basement 2", "B2"),
        (1, False, "الدور الأول", "Floor 1", "1"),
        (12, False, "الدور الثاني عشر", "Floor 12", "12"),
        (14, False, "الدور 14", "Floor 14", "14"),
        (6, True, "الروف", "Roof", "R"),
    ],
)
def test_floor_names(level: int, roof: bool, ar: str, en: str, token: str) -> None:
    assert layout.floor_labels(level, is_roof=roof) == (ar, en)
    assert layout.floor_token(level, is_roof=roof) == token


def test_desired_levels_and_codes() -> None:
    assert layout.desired_levels(3, 1) == [-1, 0, 1, 2, 3]
    code = layout.unit_code(
        "{building}-{floor}{unit}", building="A", level=3, is_roof=False, suffix="01"
    )
    assert code == "A-301"
    assert (
        layout.unit_code(
            "{building}{floor}-{unit}", building="b2", level=0, is_roof=False, suffix="a"
        )
        == "B2G-A"
    )


# ---------------- crypto ----------------


def test_encrypt_round_trip_and_purpose_binding() -> None:
    key = "unit-test-key-that-is-long-enough-123"
    token = encrypt("29001011234567", purpose="land_owners.national_id", key=key)
    assert token.startswith("v1:")
    assert "29001011234567" not in token
    assert decrypt(token, purpose="land_owners.national_id", key=key) == "29001011234567"
    # Same plaintext, different ciphertext (random nonce).
    assert token != encrypt("29001011234567", purpose="land_owners.national_id", key=key)
    with pytest.raises(DecryptionError):
        decrypt(token, purpose="contacts.national_id", key=key)
    with pytest.raises(DecryptionError):
        decrypt(token, purpose="land_owners.national_id", key="another-key-entirely-xx")
    with pytest.raises(DecryptionError):
        decrypt("garbage", purpose="land_owners.national_id", key=key)


# ---------------- schemas ----------------


def test_national_id_accepts_arabic_digits_and_rejects_bad_ones() -> None:
    owner = LandOwnerCreate(full_name_ar="حسن محمود", national_id="٢٩٠٠١٠١١٢٣٤٥٦٧")
    assert owner.national_id == "29001011234567"
    assert LandOwnerCreate(full_name_ar="حسن محمود", national_id="  ").national_id is None
    for bad in ("1234", "19001011234567", "2900101123456x"):
        with pytest.raises(ValidationError):
            LandOwnerCreate(full_name_ar="حسن محمود", national_id=bad)


def test_codes_are_normalised() -> None:
    project = ProjectCreate(code=" sd-7 ", name_ar="مشروع", city="مدينة السادات")
    assert project.code == "SD-7"
    with pytest.raises(ValidationError):
        ProjectCreate(code="أ-1", name_ar="مشروع", city="مدينة السادات")


def test_unit_net_area_must_fit() -> None:
    with pytest.raises(ValidationError):
        UnitCreate(
            floor_id="00000000-0000-0000-0000-000000000001",
            code="A-101",
            area_m2=Decimal(100),
            net_area_m2=Decimal(120),
        )


def test_bulk_layout_validation() -> None:
    tpl = {"suffix": "01", "area_m2": "120"}
    BulkUnitsCreate(from_level=1, to_level=5, units=[tpl])
    with pytest.raises(ValidationError):
        BulkUnitsCreate(from_level=5, to_level=1, units=[tpl])
    with pytest.raises(ValidationError):
        BulkUnitsCreate(from_level=1, to_level=2, units=[tpl, tpl])
    with pytest.raises(ValidationError):
        BulkUnitsCreate(
            from_level=1,
            to_level=2,
            code_pattern="{building}-{unit}",
            units=[tpl],
        )


def test_item_update_needs_exactly_one_price() -> None:
    ItemUpdate(total_price=Decimal(1_000_000))
    with pytest.raises(ValidationError):
        ItemUpdate()
    with pytest.raises(ValidationError):
        ItemUpdate(price_per_m2=Decimal(1), total_price=Decimal(1))
