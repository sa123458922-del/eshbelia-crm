"""Holds, reservations, contracts, discount approvals and documents (Phase 5)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import cairo_today
from app.modules.documents.storage import LocalStorage, set_storage
from app.modules.sales.expiry import expire_due
from app.modules.sales.models import UnitOccupancy
from app.modules.users.models import User
from tests.integration.conftest import PHONE_A, PHONE_B, Api, project_for

pytestmark = pytest.mark.integration

RULES = {"base_price_per_m2": "10000", "round_to": 1000}
PDF = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
YEAR = cairo_today().year


async def _err(crm: Api, user: User, method: str, url: str, status: int, **kw: Any) -> str:
    resp = await crm.call(user, method, url, **kw)
    assert resp.status_code == status, resp.text
    return str(resp.json()["code"])


async def priced_units(crm: Api, admin: User, code: str = "SD7", n: int = 2) -> list[Any]:
    """A project with ``n`` priced units (120 m² at 10 000/m² = 1 200 000) on the ground floor."""
    project = await project_for(crm, admin, code)
    plot = await crm.ok(
        admin, "POST", f"/projects/{project['id']}/plots", 201,
        json={"code": "P1", "area_m2": "1200"},
    )  # fmt: skip
    building = await crm.ok(
        admin, "POST", f"/plots/{plot['id']}/buildings", 201,
        json={"code": "A", "floors_above": 1},
    )  # fmt: skip
    units = [{"suffix": f"0{i + 1}", "area_m2": "120", "bedrooms": 3} for i in range(n)]
    await crm.ok(
        admin, "POST", f"/buildings/{building['id']}/units/bulk", 201,
        json={"from_level": 0, "to_level": 0, "units": units},
    )  # fmt: skip
    draft = await crm.ok(
        admin, "POST", f"/projects/{project['id']}/price-lists", 201,
        json={"name": "إطلاق", "rules": RULES},
    )  # fmt: skip
    await crm.ok(admin, "POST", f"/price-lists/{draft['id']}/generate", json={"version": 1})
    await crm.ok(admin, "POST", f"/price-lists/{draft['id']}/activate", json={"version": 1})
    page = await crm.ok(
        admin, "GET", "/units", params={"project_id": project["id"], "sort": "code"}
    )
    return list(page["items"])


async def _lead(crm: Api, user: User, project_id: str, phone: str = PHONE_A) -> Any:
    return await crm.lead(
        user,
        interest_project_id=project_id,
        contact={"full_name_ar": "محمد أحمد", "phones": [{"phone": phone}]},
    )


async def _unit(crm: Api, user: User, unit_id: str) -> Any:
    return await crm.ok(user, "GET", f"/units/{unit_id}")


async def _lead_detail(crm: Api, user: User, lead_id: str) -> Any:
    return await crm.ok(user, "GET", f"/leads/{lead_id}")


async def with_plan(crm: Api, user: User, contract: Any, template_id: str | None = None) -> Any:
    """Give a draft its payment plan (a contract is signed with one): a template, or a single
    line for the whole price. Returns the contract as it is now."""
    today = cairo_today().isoformat()
    body: dict[str, Any] = {"version": contract["version"], "start_date": today}
    if template_id is not None:
        body["template_id"] = template_id
    else:
        total = Decimal(contract["net_price"]) + Decimal(contract["maintenance_deposit"])
        body["lines"] = [{"kind": "down_payment", "due_date": today, "amount": str(total)}]
    await crm.ok(user, "PUT", f"/contracts/{contract['id']}/payment-plan", json=body)
    return await crm.ok(user, "GET", f"/contracts/{contract['id']}")


async def _reserve(crm: Api, user: User, unit: Any, lead: Any, **kw: Any) -> Any:
    body = {"unit_id": unit["id"], "lead_id": lead["id"], "deposit_amount": "50000", **kw}
    return await crm.ok(user, "POST", "/reservations", 201, json=body)


@pytest.fixture
def storage(tmp_path: Path) -> Iterator[Path]:
    set_storage(LocalStorage(tmp_path))
    yield tmp_path
    set_storage(None)


# ---------------- the unit status follows the occupancy ----------------


async def test_unit_status_is_owned_by_occupancy(
    crm: Api, admin: User, teams: dict[str, Any], db_session: AsyncSession
) -> None:
    unit, other = await priced_units(crm, admin)
    lead = await _lead(crm, teams["a1"], unit["project_id"])
    hold = await crm.ok(
        teams["a1"], "POST", "/holds", 201, json={"unit_id": unit["id"], "lead_id": lead["id"]}
    )
    assert hold["status"] == "active"
    assert hold["unit_code"] == unit["code"]
    assert (await _unit(crm, admin, unit["id"]))["status"] == "on_hold"

    # Nobody sets units.status by hand: the trigger compares it with the occupancy.
    for status in ("sold", "available"):
        with pytest.raises(DBAPIError, match="unit_status_inconsistent"):
            async with db_session.begin_nested():
                await db_session.execute(
                    text("UPDATE units SET status = CAST(:s AS unit_status) WHERE id = :i"),
                    {"s": status, "i": unit["id"]},
                )

    # An occupancy row can't be put on a land owner's unit.
    owner = await crm.ok(admin, "POST", "/land-owners", 201, json={"full_name_ar": "مالك الأرض"})
    project = unit["project_id"]
    plots = await crm.ok(admin, "GET", f"/projects/{project}/plots")
    await crm.ok(
        admin, "POST", f"/plots/{plots[0]['id']}/partners", 201,
        json={"land_owner_id": owner["id"], "owner_share_pct": "20"},
    )  # fmt: skip
    await crm.ok(
        admin, "POST", f"/units/{other['id']}/owner-share",
        json={"version": other["version"], "land_owner_id": owner["id"]},
    )  # fmt: skip
    with pytest.raises(DBAPIError, match="unit_owner_share"):
        async with db_session.begin_nested():
            await db_session.execute(
                text(
                    "INSERT INTO unit_occupancy (unit_id, stage, lead_id, contact_id, hold_id) "
                    "VALUES (:u, 'on_hold', :l, :c, :h)"
                ),
                {"u": other["id"], "l": lead["id"], "c": lead["contact_id"], "h": hold["id"]},
            )
    # A fresh lead: `lead` already holds `unit`, and would be refused LEAD_HAS_SALE first.
    newcomer = await _lead(crm, teams["a1"], unit["project_id"], phone="01099990001")
    code = await _err(
        crm, teams["a1"], "POST", "/holds", 409,
        json={"unit_id": other["id"], "lead_id": newcomer["id"]},
    )  # fmt: skip
    assert code == "UNIT_NOT_AVAILABLE"

    # Releasing deletes the occupancy row and the unit is free again.
    await crm.ok(
        teams["a1"], "POST", f"/holds/{hold['id']}/release",
        json={"version": hold["version"], "reason": "العميل تراجع"},
    )  # fmt: skip
    assert (await _unit(crm, admin, unit["id"]))["status"] == "available"
    assert await db_session.scalar(select(UnitOccupancy.unit_id)) is None


# ---------------- holds ----------------


async def test_holds_one_unit_one_lead(crm: Api, admin: User, teams: dict[str, Any]) -> None:
    unit, second = await priced_units(crm, admin)
    a1, a2 = teams["a1"], teams["a2"]
    mine = await _lead(crm, a1, unit["project_id"])
    theirs = await _lead(crm, a2, unit["project_id"], PHONE_B)

    hold = await crm.ok(
        a1, "POST", "/holds", 201, json={"unit_id": unit["id"], "lead_id": mine["id"]}
    )
    expires = datetime.fromisoformat(hold["expires_at"])
    assert timedelta(hours=47) < expires - datetime.now(UTC) <= timedelta(hours=48)

    # The unit is taken, and a lead holds one unit at a time.
    code = await _err(
        crm, a2, "POST", "/holds", 409, json={"unit_id": unit["id"], "lead_id": theirs["id"]}
    )
    assert code == "UNIT_NOT_AVAILABLE"
    code = await _err(
        crm, a1, "POST", "/holds", 409, json={"unit_id": second["id"], "lead_id": mine["id"]}
    )
    assert code == "LEAD_HAS_SALE"
    # Someone else's lead isn't visible to an agent.
    code = await _err(
        crm, a2, "POST", "/holds", 404, json={"unit_id": second["id"], "lead_id": mine["id"]}
    )
    assert code == "LEAD_NOT_FOUND"

    # A viewer may look but not hold.
    await _err(
        crm, teams["viewer"], "POST", "/holds", 403,
        json={"unit_id": second["id"], "lead_id": mine["id"]},
    )  # fmt: skip
    page = await crm.ok(a1, "GET", "/holds", params={"status": "active"})
    assert [h["id"] for h in page["items"]] == [hold["id"]]
    assert (await crm.ok(a2, "GET", "/holds"))["total"] == 0

    # The unit drawer shows the hold to those who see the lead, and only the stage to others.
    occupancy = await crm.ok(a1, "GET", f"/units/{unit['id']}/occupancy")
    assert occupancy["visible"] is True
    assert occupancy["hold"]["id"] == hold["id"]
    hidden = await crm.ok(a2, "GET", f"/units/{unit['id']}/occupancy")
    assert hidden == {**hidden, "stage": "on_hold", "visible": False, "lead_id": None}
    assert await crm.ok(a1, "GET", f"/units/{second['id']}/occupancy") is None


async def test_losing_a_lead_releases_its_hold(
    crm: Api, admin: User, teams: dict[str, Any]
) -> None:
    (unit,) = await priced_units(crm, admin, n=1)
    agent = teams["a1"]
    lead = await _lead(crm, agent, unit["project_id"])
    await crm.ok(agent, "POST", "/holds", 201, json={"unit_id": unit["id"], "lead_id": lead["id"]})
    reasons = await crm.ok(agent, "GET", "/lost-reasons")
    reason = next(r["id"] for r in reasons if r["code"] == "bought_elsewhere")
    lead = await _lead_detail(crm, agent, lead["id"])
    await crm.ok(
        agent, "PATCH", f"/leads/{lead['id']}/stage",
        json={"version": lead["version"], "stage": "lost", "lost_reason_id": reason},
    )  # fmt: skip
    assert (await _unit(crm, admin, unit["id"]))["status"] == "available"
    holds = await crm.ok(agent, "GET", "/holds", params={"lead_id": lead["id"]})
    assert holds["items"][0]["status"] == "released"


async def test_hold_duration_can_be_set_per_project(
    crm: Api, admin: User, teams: dict[str, Any]
) -> None:
    (unit,) = await priced_units(crm, admin, n=1)
    project = unit["project_id"]
    out = await crm.ok(
        admin, "PUT", f"/projects/{project}/settings/hold_duration_minutes", json={"value": 60}
    )
    assert out[0]["key"] == "hold_duration_minutes"
    assert out[0]["value"] == 60
    code = await _err(
        crm, admin, "PUT", f"/projects/{project}/settings/discount_limits", 422,
        json={"value": {"sales_agent": 3}},
    )  # fmt: skip
    assert code == "SETTING_INVALID"
    lead = await _lead(crm, teams["a1"], project)
    hold = await crm.ok(
        teams["a1"], "POST", "/holds", 201, json={"unit_id": unit["id"], "lead_id": lead["id"]}
    )
    left = datetime.fromisoformat(hold["expires_at"]) - datetime.now(UTC)
    assert timedelta(minutes=58) < left <= timedelta(minutes=60)
    removed = await crm.ok(
        admin, "PUT", f"/projects/{project}/settings/hold_duration_minutes", json={"value": None}
    )
    assert removed == []


# ---------------- reservations ----------------


async def test_reservation_converts_the_hold_and_freezes_the_price(
    crm: Api, admin: User, teams: dict[str, Any], db_session: AsyncSession
) -> None:
    unit, _ = await priced_units(crm, admin)
    agent = teams["a1"]
    lead = await _lead(crm, agent, unit["project_id"])
    hold = await crm.ok(
        agent, "POST", "/holds", 201, json={"unit_id": unit["id"], "lead_id": lead["id"]}
    )

    code = await _err(
        crm, agent, "POST", "/reservations", 422,
        json={"unit_id": unit["id"], "lead_id": lead["id"], "deposit_amount": "5000000"},
    )  # fmt: skip
    assert code == "VALIDATION_FAILED"

    reservation = await _reserve(crm, agent, unit, lead, receipt_number="R-100")
    assert reservation["reservation_number"] == f"ESH-R-{YEAR}-000001"
    assert reservation["hold_id"] == hold["id"]
    assert reservation["unit_price_snapshot"] == "1200000.00"
    assert reservation["status"] == "active"
    left = datetime.fromisoformat(reservation["expires_at"]) - datetime.now(UTC)
    assert timedelta(days=13, hours=23) < left <= timedelta(days=14)

    assert (await _unit(crm, admin, unit["id"]))["status"] == "reserved"
    holds = await crm.ok(agent, "GET", "/holds", params={"lead_id": lead["id"]})
    assert holds["items"][0]["status"] == "converted"
    detail = await _lead_detail(crm, agent, lead["id"])
    assert detail["stage"] == "reservation"

    # A later price change doesn't touch the reservation.
    await db_session.execute(
        text("UPDATE units SET total_price = 1500000 WHERE id = :i"), {"i": unit["id"]}
    )
    again = await crm.ok(agent, "GET", f"/reservations/{reservation['id']}")
    assert again["unit_price_snapshot"] == "1200000.00"

    # Receipt numbers are unique.
    other_lead = await _lead(crm, teams["a2"], unit["project_id"], PHONE_B)
    units = await crm.ok(admin, "GET", "/units", params={"sort": "code"})
    free = next(u for u in units["items"] if u["status"] == "available")
    code = await _err(
        crm, teams["a2"], "POST", "/reservations", 409,
        json={"unit_id": free["id"], "lead_id": other_lead["id"], "deposit_amount": "1000",
              "receipt_number": "R-100"},
    )  # fmt: skip
    assert code == "CODE_TAKEN"

    # Search and filters.
    page = await crm.ok(agent, "GET", "/reservations", params={"q": "محمد", "status": "active"})
    assert page["total"] == 1
    assert page["items"][0]["contact_name_ar"] == "محمد أحمد"
    page = await crm.ok(agent, "GET", "/reservations", params={"q": "000001"})
    assert page["total"] == 1

    # Extending, then cancelling: the unit is freed and the lead goes back to negotiation.
    later = (datetime.now(UTC) + timedelta(days=30)).isoformat()
    extended = await crm.ok(
        agent, "PATCH", f"/reservations/{reservation['id']}",
        json={"version": reservation["version"], "expires_at": later},
    )  # fmt: skip
    cancelled = await crm.ok(
        agent, "POST", f"/reservations/{reservation['id']}/cancel",
        json={"version": extended["version"], "reason": "ظروف مالية"},
    )  # fmt: skip
    assert cancelled["status"] == "cancelled"
    assert (await _unit(crm, admin, unit["id"]))["status"] == "available"
    detail = await _lead_detail(crm, agent, lead["id"])
    assert detail["stage"] == "negotiation"
    code = await _err(
        crm, agent, "POST", f"/reservations/{reservation['id']}/cancel", 409,
        json={"version": cancelled["version"], "reason": "مرة أخرى"},
    )  # fmt: skip
    assert code == "RESERVATION_NOT_ACTIVE"


async def test_a_reserved_unit_is_not_for_others(
    crm: Api, admin: User, teams: dict[str, Any]
) -> None:
    (unit,) = await priced_units(crm, admin, n=1)
    mine = await _lead(crm, teams["a1"], unit["project_id"])
    theirs = await _lead(crm, teams["b1"], unit["project_id"], PHONE_B)
    reservation = await _reserve(crm, teams["a1"], unit, mine)
    for url, body in (
        ("/holds", {"unit_id": unit["id"], "lead_id": theirs["id"]}),
        ("/reservations", {"unit_id": unit["id"], "lead_id": theirs["id"], "deposit_amount": "1"}),
        ("/contracts", {"unit_id": unit["id"], "lead_id": theirs["id"]}),
    ):
        code = await _err(crm, teams["b1"], "POST", url, 409, json=body)
        assert code == "UNIT_NOT_AVAILABLE"
    # Another team doesn't see the reservation.
    await _err(crm, teams["b1"], "GET", f"/reservations/{reservation['id']}", 404)
    assert (await crm.ok(teams["m1"], "GET", "/reservations"))["total"] == 1
    assert (await crm.ok(teams["m2"], "GET", "/reservations"))["total"] == 0


async def test_expired_holds_and_reservations_are_released(
    crm: Api, admin: User, teams: dict[str, Any], db_session: AsyncSession
) -> None:
    held, reserved = await priced_units(crm, admin)
    a1, a2 = teams["a1"], teams["a2"]
    lead1 = await _lead(crm, a1, held["project_id"])
    lead2 = await _lead(crm, a2, held["project_id"], PHONE_B)
    hold = await crm.ok(
        a1, "POST", "/holds", 201, json={"unit_id": held["id"], "lead_id": lead1["id"]}
    )
    reservation = await _reserve(crm, a2, reserved, lead2)

    now = datetime.now(UTC)
    result = await expire_due(db_session, now)
    assert (result.holds, result.reservations) == (0, 0)  # nothing due yet
    await db_session.execute(
        text(
            "UPDATE unit_holds SET created_at = now() - interval '3 days', "
            "expires_at = now() - interval '1 minute' WHERE id = :i"
        ),
        {"i": hold["id"]},
    )
    await db_session.execute(
        text(
            "UPDATE reservations SET reserved_at = now() - interval '20 days', "
            "expires_at = now() - interval '1 minute' WHERE id = :i"
        ),
        {"i": reservation["id"]},
    )
    result = await expire_due(db_session, datetime.now(UTC))
    assert (result.holds, result.reservations) == (1, 1)

    assert (await _unit(crm, admin, held["id"]))["status"] == "available"
    assert (await _unit(crm, admin, reserved["id"]))["status"] == "available"
    holds = await crm.ok(a1, "GET", "/holds", params={"lead_id": lead1["id"]})
    assert holds["items"][0]["status"] == "expired"
    out = await crm.ok(a2, "GET", f"/reservations/{reservation['id']}")
    assert out["status"] == "expired"
    assert (await _lead_detail(crm, a2, lead2["id"]))["stage"] == "negotiation"


# ---------------- contracts ----------------


async def test_contract_from_reservation_to_signature(
    crm: Api, admin: User, teams: dict[str, Any], db_session: AsyncSession
) -> None:
    (unit,) = await priced_units(crm, admin, n=1)
    agent = teams["a1"]
    lead = await _lead(crm, agent, unit["project_id"])
    reservation = await _reserve(crm, agent, unit, lead)

    contract = await crm.ok(
        agent, "POST", "/contracts", 201,
        json={"reservation_id": reservation["id"], "discount_amount": "12000",
              "maintenance_deposit": "60000"},
    )  # fmt: skip
    assert contract["contract_number"] == f"ESH-C-{YEAR}-000001"
    assert contract["status"] == "draft"
    assert contract["list_price"] == "1200000.00"
    assert contract["discount_pct"] == "1.0000"
    assert contract["net_price"] == "1188000.00"
    assert contract["reservation_number"] == reservation["reservation_number"]
    # Signing needs the payment plan (phase 6).
    assert contract["can_sign"] is False
    assert contract["sign_blocked_reason"] == "PLAN_REQUIRED"
    code = await _err(
        crm, agent, "POST", f"/contracts/{contract['id']}/sign", 409,
        json={"version": contract["version"]},
    )  # fmt: skip
    assert code == "PLAN_REQUIRED"
    assert [p["share_pct"] for p in contract["parties"]] == ["100.00"]
    assert (await _unit(crm, admin, unit["id"]))["status"] == "reserved"
    assert (await _lead_detail(crm, agent, lead["id"]))["stage"] == "contract"
    converted = await crm.ok(agent, "GET", f"/reservations/{reservation['id']}")
    assert converted["status"] == "converted"
    assert converted["contract_id"] == contract["id"]

    # Joint buyers must add up to 100%.
    spouse = await crm.contact(agent, PHONE_B, full_name_ar="سارة علي")
    code = await _err(
        crm, agent, "PATCH", f"/contracts/{contract['id']}", 422,
        json={"version": contract["version"], "parties": [
            {"contact_id": lead["contact_id"], "share_pct": "50"},
            {"contact_id": spouse["id"], "share_pct": "40"},
        ]},
    )  # fmt: skip
    assert code == "PARTY_SHARES_INVALID"
    contract = await crm.ok(
        agent, "PATCH", f"/contracts/{contract['id']}",
        json={"version": contract["version"], "parties": [
            {"contact_id": spouse["id"], "share_pct": "50"},
            {"contact_id": lead["contact_id"], "share_pct": "50"},
        ]},
    )  # fmt: skip
    assert [(p["contact_name_ar"], p["is_primary"]) for p in contract["parties"]] == [
        ("محمد أحمد", True),
        ("سارة علي", False),
    ]
    by_spouse = await crm.ok(agent, "GET", "/contracts", params={"contact_id": spouse["id"]})
    assert by_spouse["total"] == 1

    contract = await with_plan(crm, agent, contract)
    assert contract["can_sign"] is True
    future = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    code = await _err(
        crm, agent, "POST", f"/contracts/{contract['id']}/sign", 422,
        json={"version": contract["version"], "signed_at": future},
    )  # fmt: skip
    assert code == "ACTIVITY_IN_FUTURE"
    signed = await crm.ok(
        agent, "POST", f"/contracts/{contract['id']}/sign", json={"version": contract["version"]}
    )
    assert signed["status"] == "signed"
    assert signed["signed_by_id"] == str(agent.id)
    assert (await _unit(crm, admin, unit["id"]))["status"] == "contracted"
    won = await _lead_detail(crm, agent, lead["id"])
    assert won["stage"] == "won"
    stages = await db_session.execute(
        text(
            "SELECT to_stage::text, is_system FROM lead_stage_history "
            "WHERE lead_id = :i ORDER BY changed_at"
        ),
        {"i": lead["id"]},
    )
    assert [tuple(r) for r in stages] == [
        ("new", False),
        ("reservation", True),
        ("contract", True),
        ("won", True),
    ]

    # Signed contracts are read-only here (cancellation is its own flow, phase 8).
    code = await _err(
        crm, agent, "PATCH", f"/contracts/{contract['id']}", 409,
        json={"version": signed["version"], "notes": "تعديل"},
    )  # fmt: skip
    assert code == "CONTRACT_NOT_DRAFT"
    code = await _err(
        crm, teams["m1"], "POST", f"/contracts/{contract['id']}/void", 409,
        json={"version": signed["version"], "reason": "خطأ"},
    )  # fmt: skip
    assert code == "CONTRACT_NOT_DRAFT"
    sales = await crm.ok(agent, "GET", f"/leads/{lead['id']}/sales")
    assert [c["status"] for c in sales["contracts"]] == ["signed"]
    assert [r["status"] for r in sales["reservations"]] == ["converted"]


async def test_direct_contract_and_voiding_drafts(
    crm: Api, admin: User, teams: dict[str, Any]
) -> None:
    direct_unit, reserved_unit = await priced_units(crm, admin)
    agent, manager = teams["a1"], teams["m1"]
    cash = await _lead(crm, agent, direct_unit["project_id"])
    contract = await crm.ok(
        agent, "POST", "/contracts", 201, json={"lead_id": cash["id"], "unit_id": direct_unit["id"]}
    )
    assert contract["reservation_id"] is None
    assert (await _unit(crm, admin, direct_unit["id"]))["status"] == "reserved"

    # Agents can't void; a manager voids and the unit is freed.
    await _err(
        crm, agent, "POST", f"/contracts/{contract['id']}/void", 403,
        json={"version": contract["version"], "reason": "خطأ"},
    )  # fmt: skip
    voided = await crm.ok(
        manager, "POST", f"/contracts/{contract['id']}/void",
        json={"version": contract["version"], "reason": "العميل تراجع"},
    )  # fmt: skip
    assert voided["status"] == "cancelled"
    assert (await _unit(crm, admin, direct_unit["id"]))["status"] == "available"
    assert (await _lead_detail(crm, agent, cash["id"]))["stage"] == "negotiation"

    # Voiding a draft made from a reservation gives the reservation back.
    other = await _lead(crm, agent, reserved_unit["project_id"], PHONE_B)
    reservation = await _reserve(crm, agent, reserved_unit, other)
    draft = await crm.ok(
        agent, "POST", "/contracts", 201, json={"reservation_id": reservation["id"]}
    )
    await crm.ok(
        manager, "POST", f"/contracts/{draft['id']}/void",
        json={"version": draft["version"], "reason": "بيانات خاطئة"},
    )  # fmt: skip
    back = await crm.ok(agent, "GET", f"/reservations/{reservation['id']}")
    assert back["status"] == "active"
    assert back["contract_id"] is None
    assert (await _unit(crm, admin, reserved_unit["id"]))["status"] == "reserved"
    assert (await _lead_detail(crm, agent, other["id"]))["stage"] == "reservation"
    # And a new draft can be made from it.
    again = await crm.ok(
        agent, "POST", "/contracts", 201, json={"reservation_id": reservation["id"]}
    )
    assert again["contract_number"] == f"ESH-C-{YEAR}-000003"

    listed = await crm.ok(agent, "GET", "/contracts", params={"status": "cancelled"})
    assert listed["total"] == 2


# ---------------- discount approval ----------------


async def test_discount_above_the_limit_needs_approval(
    crm: Api, admin: User, teams: dict[str, Any]
) -> None:
    (unit,) = await priced_units(crm, admin, n=1)
    agent, manager, director = teams["a1"], teams["m1"], teams["director"]
    lead = await _lead(crm, agent, unit["project_id"])
    reservation = await _reserve(crm, agent, unit, lead)

    # 3% is over an agent's 2%.
    contract = await crm.ok(
        agent, "POST", "/contracts", 201,
        json={"reservation_id": reservation["id"], "discount_amount": "36000"},
    )  # fmt: skip
    # A template plan follows the discount changes below.
    cash = await crm.ok(
        admin, "POST", "/payment-plans", 201, json={"name_ar": "كاش", "plan_type": "cash"}
    )
    contract = await with_plan(crm, agent, contract, cash["id"])
    assert contract["status"] == "pending_approval"
    assert contract["can_sign"] is False
    assert contract["sign_blocked_reason"] == "DISCOUNT_NOT_APPROVED"
    assert contract["my_discount_limit"] == "2"
    (request,) = contract["approvals"]
    assert request["status"] == "pending"
    assert request["required_discount_pct"] == "3.0000"
    code = await _err(
        crm, agent, "POST", f"/contracts/{contract['id']}/sign", 409,
        json={"version": contract["version"]},
    )  # fmt: skip
    assert code == "DISCOUNT_NOT_APPROVED"

    # The agent can't approve; the manager's inbox says they can.
    await _err(crm, agent, "POST", f"/approvals/{request['id']}/approve", 403, json={"version": 1})
    inbox = await crm.ok(manager, "GET", "/approvals", params={"status": "pending"})
    (item,) = inbox["items"]
    assert item["can_decide"] is True
    assert item["contract_number"] == contract["contract_number"]
    assert item["requested_by_name"] == "وكيل 1"
    mine = await crm.ok(agent, "GET", "/approvals", params={"mine": True})
    assert mine["items"][0]["can_decide"] is False
    assert (await crm.ok(teams["m2"], "GET", "/approvals"))["total"] == 0  # other team

    approved = await crm.ok(
        manager, "POST", f"/approvals/{request['id']}/approve", json={"version": 1}
    )
    assert approved["status"] == "approved"
    contract = await crm.ok(agent, "GET", f"/contracts/{contract['id']}")
    assert contract["status"] == "draft"
    assert contract["can_sign"] is True  # an approval for exactly this discount

    # Raising the discount voids the approval; 7% is over the manager's 5%.
    contract = await crm.ok(
        agent, "PATCH", f"/contracts/{contract['id']}",
        json={"version": contract["version"], "discount_amount": "84000",
              "approval_notes": "عميل نقدي"},
    )  # fmt: skip
    assert contract["status"] == "pending_approval"
    assert contract["discount_approval_id"] is None
    pending = next(a for a in contract["approvals"] if a["status"] == "pending")
    assert pending["request_notes"] == "عميل نقدي"
    code = await _err(
        crm, manager, "POST", f"/approvals/{pending['id']}/approve", 403, json={"version": 1}
    )
    assert code == "APPROVAL_OVER_LIMIT"
    inbox = await crm.ok(manager, "GET", "/approvals", params={"status": "pending"})
    assert inbox["items"][0]["can_decide"] is False

    # The director rejects: nobody can sign this discount, even within their own limit.
    rejected = await crm.ok(
        director, "POST", f"/approvals/{pending['id']}/reject",
        json={"version": 1, "notes": "كبير جدًا"},
    )  # fmt: skip
    assert rejected["status"] == "rejected"
    contract = await crm.ok(director, "GET", f"/contracts/{contract['id']}")
    assert contract["status"] == "draft"
    assert contract["can_sign"] is False
    code = await _err(
        crm, director, "POST", f"/contracts/{contract['id']}/sign", 409,
        json={"version": contract["version"]},
    )  # fmt: skip
    assert code == "DISCOUNT_NOT_APPROVED"

    # Lowering it to the agent's own limit makes it signable again.
    contract = await crm.ok(
        agent, "PATCH", f"/contracts/{contract['id']}",
        json={"version": contract["version"], "discount_amount": "24000"},
    )  # fmt: skip
    assert contract["status"] == "draft"
    assert contract["can_sign"] is True
    statuses = sorted(a["status"] for a in contract["approvals"])
    assert statuses == ["approved", "rejected", "withdrawn"] or statuses == [
        "approved",
        "rejected",
    ]


async def test_requesters_cannot_approve_their_own_discount(
    crm: Api, admin: User, teams: dict[str, Any]
) -> None:
    (unit,) = await priced_units(crm, admin, n=1)
    manager = teams["m1"]
    lead = await _lead(crm, manager, unit["project_id"])
    contract = await crm.ok(
        manager, "POST", "/contracts", 201,
        json={"lead_id": lead["id"], "unit_id": unit["id"], "discount_amount": "72000"},
    )  # fmt: skip
    (request,) = contract["approvals"]
    code = await _err(
        crm, manager, "POST", f"/approvals/{request['id']}/approve", 403, json={"version": 1}
    )
    assert code == "APPROVAL_OWN_REQUEST"
    await crm.ok(
        teams["director"], "POST", f"/approvals/{request['id']}/approve", json={"version": 1}
    )
    code = await _err(
        crm, teams["director"], "POST", f"/approvals/{request['id']}/approve", 409,
        json={"version": 2},
    )  # fmt: skip
    assert code == "APPROVAL_NOT_PENDING"


# ---------------- documents ----------------


async def test_documents_follow_their_record(
    crm: Api, admin: User, teams: dict[str, Any], storage: Path
) -> None:
    (unit,) = await priced_units(crm, admin, n=1)
    agent = teams["a1"]
    lead = await _lead(crm, agent, unit["project_id"])
    contract = await crm.ok(
        agent, "POST", "/contracts", 201, json={"lead_id": lead["id"], "unit_id": unit["id"]}
    )

    def upload(content: bytes, name: str, kind: str = "contract_pdf") -> dict[str, Any]:
        return {
            "files": {"file": (name, content, "application/octet-stream")},
            "data": {"kind": kind, "contract_id": contract["id"]},
        }

    doc = await crm.ok(agent, "POST", "/documents", 201, **upload(PDF, "../../عقد موقع.exe"))
    assert doc["mime_type"] == "application/pdf"
    assert doc["filename"] == "عقد موقع.pdf"
    assert doc["size_bytes"] == len(PDF)
    assert list(storage.rglob("*.pdf"))  # noqa: ASYNC240

    # The type comes from the content, not the name.
    code = await _err(
        crm, agent, "POST", "/documents", 422, **upload(b"MZ\x90\x00 not a pdf", "scan.pdf")
    )
    assert code == "DOCUMENT_TYPE_INVALID"
    # Exactly one owner.
    code = await _err(
        crm, agent, "POST", "/documents", 422,
        files={"file": ("a.pdf", PDF, "application/pdf")},
        data={"kind": "other", "contract_id": contract["id"], "unit_id": unit["id"]},
    )  # fmt: skip
    assert code == "VALIDATION_FAILED"

    listed = await crm.ok(agent, "GET", "/documents", params={"contract_id": contract["id"]})
    assert [d["id"] for d in listed] == [doc["id"]]
    resp = await crm.call(agent, "GET", f"/documents/{doc['id']}/file", params={"download": True})
    assert resp.status_code == 200
    assert resp.content == PDF
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.headers["content-disposition"].startswith("attachment; filename*=UTF-8''")
    assert resp.headers["x-content-type-options"] == "nosniff"

    # Another team's agent can't see or fetch it.
    await _err(crm, teams["b1"], "GET", "/documents", 404, params={"contract_id": contract["id"]})
    await _err(crm, teams["b1"], "GET", f"/documents/{doc['id']}/file", 404)
    # A viewer may read contracts but not upload to them.
    await _err(crm, teams["viewer"], "POST", "/documents", 403, **upload(PDF, "x.pdf"))

    # Attached as the signed scan, it can't be deleted until detached.
    contract = await with_plan(crm, agent, contract)
    signed = await crm.ok(
        agent, "POST", f"/contracts/{contract['id']}/sign",
        json={"version": contract["version"], "signed_document_id": doc["id"]},
    )  # fmt: skip
    assert signed["signed_document_id"] == doc["id"]
    code = await _err(crm, agent, "DELETE", f"/documents/{doc['id']}", 409)
    assert code == "DOCUMENT_IN_USE"
    detached = await crm.ok(
        agent, "PUT", f"/contracts/{contract['id']}/signed-document",
        json={"version": signed["version"], "document_id": None},
    )  # fmt: skip
    assert detached["signed_document_id"] is None
    await crm.ok(agent, "DELETE", f"/documents/{doc['id']}", 204)
    assert await crm.ok(agent, "GET", "/documents", params={"contract_id": contract["id"]}) == []


async def test_partnership_agreement_document(crm: Api, admin: User, storage: Path) -> None:
    project = await project_for(crm, admin)
    plot = await crm.ok(
        admin, "POST", f"/projects/{project['id']}/plots", 201,
        json={"code": "P1", "area_m2": "900"},
    )  # fmt: skip
    owner = await crm.ok(admin, "POST", "/land-owners", 201, json={"full_name_ar": "مالك"})
    partnership = await crm.ok(
        admin, "POST", f"/plots/{plot['id']}/partners", 201,
        json={"land_owner_id": owner["id"], "owner_share_pct": "30"},
    )  # fmt: skip
    image = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    doc = await crm.ok(
        admin, "POST", "/documents", 201,
        files={"file": ("agreement.png", image, "image/png")},
        data={"kind": "agreement", "plot_id": plot["id"]},
    )  # fmt: skip
    assert doc["mime_type"] == "image/png"
    updated = await crm.ok(
        admin, "PATCH", f"/plot-partnerships/{partnership['id']}",
        json={"version": partnership["version"], "agreement_document_id": doc["id"]},
    )  # fmt: skip
    assert updated["agreement_document_id"] == doc["id"]
    code = await _err(crm, admin, "DELETE", f"/documents/{doc['id']}", 409)
    assert code == "DOCUMENT_IN_USE"
