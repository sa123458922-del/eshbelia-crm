from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import cairo_today
from app.core.crypto import decrypt
from app.core.permissions import Role
from app.modules.audit.models import AuditLog
from app.modules.inventory.models import LandOwner, PriceList, Unit
from app.modules.inventory.service import NATIONAL_ID_PURPOSE
from app.modules.users.models import User
from tests.conftest import UserFactory

pytestmark = pytest.mark.integration

Auth = Callable[[User], dict[str, str]]
API = "/api/v1"


class Inv:
    """Small helper that builds a project tree through the API."""

    def __init__(self, http: AsyncClient, headers: dict[str, str]) -> None:
        self.http = http
        self.h = headers

    async def ok(self, method: str, url: str, expect: int = 200, **kw: Any) -> Any:
        resp = await self.http.request(method, f"{API}{url}", headers=self.h, **kw)
        assert resp.status_code == expect, resp.text
        return resp.json() if resp.content else None

    async def project(self, code: str = "SD7") -> Any:
        return await self.ok(
            "POST",
            "/projects",
            201,
            json={"code": code, "name_ar": "إشبيلية السابع", "city": "مدينة السادات"},
        )

    async def plot(self, project_id: str, code: str = "P1", **kw: Any) -> Any:
        body = {"code": code, "area_m2": "1200", **kw}
        return await self.ok("POST", f"/projects/{project_id}/plots", 201, json=body)

    async def building(self, plot_id: str, code: str = "A", **kw: Any) -> Any:
        body = {"code": code, "floors_above": 3, "has_roof": True, **kw}
        return await self.ok("POST", f"/plots/{plot_id}/buildings", 201, json=body)

    async def bulk(self, building_id: str, frm: int = 0, to: int = 3, n: int = 2) -> Any:
        units = [{"suffix": f"0{i + 1}", "area_m2": "120", "bedrooms": 3} for i in range(n)]
        return await self.ok(
            "POST",
            f"/buildings/{building_id}/units/bulk",
            201,
            json={"from_level": frm, "to_level": to, "units": units},
        )

    async def tree(self) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        project = await self.project()
        plot = await self.plot(project["id"])
        building = await self.building(plot["id"])
        return project, plot, building


@pytest.fixture
def inv(http: AsyncClient, admin_headers: dict[str, str]) -> Inv:
    return Inv(http, admin_headers)


# ---------------- structure ----------------


async def test_building_floors_follow_counts(inv: Inv, db_session: AsyncSession) -> None:
    _, _, building = await inv.tree()
    levels = [(f["level"], f["is_roof"], f["label_ar"]) for f in building["floors"]]
    assert levels == [
        (4, True, "الروف"),
        (3, False, "الدور الثالث"),
        (2, False, "الدور الثاني"),
        (1, False, "الدور الأول"),
        (0, False, "الدور الأرضي"),
    ]

    # Add a basement and two floors: the roof moves up, new floors appear.
    updated = await inv.ok(
        "PATCH",
        f"/buildings/{building['id']}",
        json={"version": building["version"], "floors_above": 5, "floors_below": 1},
    )
    assert [f["level"] for f in updated["floors"]] == [6, 5, 4, 3, 2, 1, 0, -1]
    assert updated["floors"][0]["is_roof"]

    # A floor with units can't disappear.
    await inv.bulk(building["id"], 5, 5, 1)
    resp = await inv.http.patch(
        f"{API}/buildings/{building['id']}",
        headers=inv.h,
        json={"version": updated["version"], "floors_above": 4},
    )
    assert resp.status_code == 409
    assert resp.json()["code"] == "FLOOR_HAS_UNITS"
    # Tests share one session across requests; production rolls back a failed request.
    await db_session.rollback()

    # Shrinking empty floors and dropping the roof works.
    smaller = await inv.ok(
        "PATCH",
        f"/buildings/{building['id']}",
        json={"version": updated["version"], "floors_below": 0, "has_roof": False},
    )
    assert [f["level"] for f in smaller["floors"]] == [5, 4, 3, 2, 1, 0]


async def test_codes_are_unique_case_insensitively(inv: Inv) -> None:
    project = await inv.project("SD7")
    resp = await inv.http.post(
        f"{API}/projects",
        headers=inv.h,
        json={"code": "sd7", "name_ar": "مكرر", "city": "مدينة السادات"},
    )
    assert resp.status_code == 409
    assert resp.json()["code"] == "CODE_TAKEN"
    await inv.plot(project["id"], "P1")
    resp = await inv.http.post(
        f"{API}/projects/{project['id']}/plots", headers=inv.h, json={"code": "p1", "area_m2": 1}
    )
    assert resp.json()["code"] == "CODE_TAKEN"


async def test_delete_is_blocked_while_children_exist(inv: Inv) -> None:
    project, plot, building = await inv.tree()
    for url in (f"/projects/{project['id']}", f"/plots/{plot['id']}"):
        resp = await inv.http.delete(f"{API}{url}", headers=inv.h)
        assert resp.status_code == 409
        assert resp.json()["code"] == "IN_USE"
    await inv.ok("DELETE", f"/buildings/{building['id']}", 204)
    await inv.ok("DELETE", f"/plots/{plot['id']}", 204)
    await inv.ok("DELETE", f"/projects/{project['id']}", 204)
    await inv.ok("GET", f"/projects/{project['id']}", 404)


async def test_version_conflict(inv: Inv) -> None:
    project = await inv.project()
    await inv.ok("PATCH", f"/projects/{project['id']}", json={"version": 1, "district": "الحي 7"})
    resp = await inv.http.patch(
        f"{API}/projects/{project['id']}", headers=inv.h, json={"version": 1, "district": "x"}
    )
    assert resp.status_code == 409
    assert resp.json()["code"] == "VERSION_CONFLICT"


# ---------------- units ----------------


async def test_bulk_units_and_search(inv: Inv) -> None:
    project, _, building = await inv.tree()
    result = await inv.bulk(building["id"], 0, 3, 2)
    assert result == {"created": 8, "skipped_codes": []}
    again = await inv.bulk(building["id"], 3, 4, 2)  # floor 3 exists; roof is new
    assert again["created"] == 2
    assert again["skipped_codes"] == ["A-301", "A-302"]

    page = await inv.ok("GET", "/units", params={"project_id": project["id"], "q": "a-g"})
    assert [u["code"] for u in page["items"]] == ["A-G01", "A-G02"]
    assert page["items"][0]["floor_label_ar"] == "الدور الأرضي"

    page = await inv.ok("GET", "/units", params={"q": "R0", "sort": "-code"})
    assert [u["code"] for u in page["items"]] == ["A-R02", "A-R01"]

    resp = await inv.http.post(
        f"{API}/buildings/{building['id']}/units/bulk",
        headers=inv.h,
        json={"from_level": 0, "to_level": 9, "units": [{"suffix": "9", "area_m2": 1}]},
    )
    assert resp.status_code == 422
    assert resp.json()["missing_levels"] == [5, 6, 7, 8, 9]


async def test_unit_create_edit_and_floor_must_match(inv: Inv) -> None:
    project, plot, building = await inv.tree()
    other = await inv.building(plot["id"], "B")
    ground = next(f for f in building["floors"] if f["level"] == 0)
    unit = await inv.ok(
        "POST",
        f"/buildings/{building['id']}/units",
        201,
        json={"floor_id": ground["id"], "code": "a-g1", "area_m2": "150.5", "view": "garden"},
    )
    assert unit["code"] == "A-G1"
    assert unit["status"] == "available"
    assert unit["total_price"] is None

    resp = await inv.http.patch(
        f"{API}/units/{unit['id']}",
        headers=inv.h,
        json={"version": unit["version"], "floor_id": other["floors"][0]["id"]},
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "FLOOR_NOT_IN_BUILDING"

    edited = await inv.ok(
        "PATCH",
        f"/units/{unit['id']}",
        json={"version": unit["version"], "net_area_m2": "130", "finishing": "fully_finished"},
    )
    assert edited["finishing"] == "fully_finished"
    resp = await inv.http.patch(
        f"{API}/units/{unit['id']}",
        headers=inv.h,
        json={"version": edited["version"], "area_m2": "100"},
    )
    assert resp.status_code == 422  # net 130 > gross 100
    assert project["id"] == edited["project_id"]


# ---------------- partners & owner shares ----------------


async def _partner_setup(inv: Inv) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    project = await inv.project()
    plot = await inv.plot(project["id"], ownership="partnership")
    building = await inv.building(plot["id"])
    await inv.bulk(building["id"], 1, 1, 2)
    owner = await inv.ok(
        "POST",
        "/land-owners",
        201,
        json={"full_name_ar": "الحاج حسن", "national_id": "٢٩٠٠١٠١١٢٣٤٥٦٧", "phone": "01001234567"},
    )
    return plot, building, owner


async def test_land_owner_national_id_is_encrypted(inv: Inv, db_session: AsyncSession) -> None:
    _, _, owner = await _partner_setup(inv)
    assert owner["national_id_last4"] == "4567"
    assert "national_id" not in owner
    assert owner["phone_e164"] == "+201001234567"
    row = await db_session.get(LandOwner, owner["id"])
    assert row is not None
    assert row.national_id_enc is not None
    assert "29001011234567" not in row.national_id_enc
    assert decrypt(row.national_id_enc, purpose=NATIONAL_ID_PURPOSE) == "29001011234567"
    page = await inv.ok("GET", "/land-owners", params={"q": "4567"})
    assert page["total"] == 1


async def test_owner_share_flow(inv: Inv, db_session: AsyncSession) -> None:
    plot, _, owner = await _partner_setup(inv)
    unit = (await inv.ok("GET", "/units", params={"q": "A-101"}))["items"][0]

    # Not a partner yet.
    resp = await inv.http.post(
        f"{API}/units/{unit['id']}/owner-share",
        headers=inv.h,
        json={"version": unit["version"], "land_owner_id": owner["id"]},
    )
    assert resp.json()["code"] == "OWNER_NOT_PARTNER"

    partner = await inv.ok(
        "POST",
        f"/plots/{plot['id']}/partners",
        201,
        json={"land_owner_id": owner["id"], "owner_share_pct": "60"},
    )
    assert partner["land_owner"]["full_name_ar"] == "الحاج حسن"
    other = await inv.ok("POST", "/land-owners", 201, json={"full_name_ar": "سيد عبد الله"})
    resp = await inv.http.post(
        f"{API}/plots/{plot['id']}/partners",
        headers=inv.h,
        json={"land_owner_id": other["id"], "owner_share_pct": "40.01"},
    )
    assert resp.json()["code"] == "PARTNER_SHARES_EXCEED"
    assert resp.json()["available_pct"] == "40.00"

    shared = await inv.ok(
        "POST",
        f"/units/{unit['id']}/owner-share",
        json={"version": unit["version"], "land_owner_id": owner["id"]},
    )
    assert shared["status"] == "owner_share"
    assert shared["land_owner"]["id"] == owner["id"]

    # Partner can't leave while holding units; plot can't become "owned".
    resp = await inv.http.delete(f"{API}/plot-partnerships/{partner['id']}", headers=inv.h)
    assert resp.json()["code"] == "IN_USE"
    resp = await inv.http.patch(
        f"{API}/plots/{plot['id']}",
        headers=inv.h,
        json={"version": plot["version"], "ownership": "owned"},
    )
    assert resp.json()["code"] == "PLOT_HAS_PARTNERS"

    plots = await inv.ok("GET", f"/projects/{plot['project_id']}/plots")
    assert plots[0]["partnerships"][0]["owner_share_units"] == 1

    released = await inv.ok(
        "POST",
        f"/units/{unit['id']}/owner-share/release",
        json={"version": shared["version"], "reason": "اتفاق تعديل الحصة"},
    )
    assert released["status"] == "available"
    assert released["land_owner"] is None
    event = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.entity_id == unit["id"], AuditLog.reason == "اتفاق تعديل الحصة"
            )
        )
    ).scalar_one()
    assert event.after == {"status": "available", "land_owner_id": None}


async def test_partnership_terms_hidden_without_permission(
    inv: Inv, http: AsyncClient, make_user: UserFactory, auth_for: Auth
) -> None:
    plot, _, owner = await _partner_setup(inv)
    await inv.ok(
        "POST",
        f"/plots/{plot['id']}/partners",
        201,
        json={"land_owner_id": owner["id"], "owner_share_pct": "30"},
    )
    agent = auth_for(await make_user(Role.SALES_AGENT))
    resp = await http.get(f"{API}/projects/{plot['project_id']}/plots", headers=agent)
    assert resp.status_code == 200
    assert resp.json()[0]["partnerships"] == []
    assert (await http.get(f"{API}/land-owners", headers=agent)).status_code == 403


# ---------------- status guard (database) ----------------


async def test_db_rejects_status_that_contradicts_the_unit(
    inv: Inv, db_session: AsyncSession
) -> None:
    _, _, building = await inv.tree()
    await inv.bulk(building["id"], 1, 1, 1)
    unit_id = (await db_session.execute(select(Unit.id))).scalar_one()
    for sql in (
        "UPDATE units SET status = 'sold' WHERE id = :id",
        "UPDATE units SET status = 'owner_share' WHERE id = :id",
    ):
        with pytest.raises(DBAPIError) as exc:
            async with db_session.begin_nested():
                await db_session.execute(text(sql), {"id": unit_id})
        assert "unit_status_inconsistent" in str(exc.value) or "ck_units" in str(exc.value)


# ---------------- price lists ----------------

RULES = {
    "base_price_per_m2": "10000",
    "floor_adjustments": {"0": "-500", "1": "0", "2": "250"},
    "roof_adjustment": "1000",
    "round_to": 1000,
}


async def test_price_list_lifecycle(inv: Inv, db_session: AsyncSession) -> None:
    project, _, building = await inv.tree()
    await inv.bulk(building["id"], 0, 2, 2)  # 6 units, 120 m² each

    draft = await inv.ok(
        "POST",
        f"/projects/{project['id']}/price-lists",
        201,
        json={"name": "إطلاق", "rules": RULES},
    )
    assert draft["number"] == 1
    assert draft["status"] == "draft"

    # Can't go live without prices.
    resp = await inv.http.post(
        f"{API}/price-lists/{draft['id']}/activate", headers=inv.h, json={"version": 1}
    )
    assert resp.json()["code"] == "PRICE_LIST_INCOMPLETE"
    assert resp.json()["missing_count"] == 6

    detail = await inv.ok(
        "POST", f"/price-lists/{draft['id']}/generate", json={"version": draft["version"]}
    )
    totals = {i["unit_code"]: i["total_price"] for i in detail["items"]}
    assert totals["A-G01"] == "1140000.00"  # 9 500 x 120
    assert totals["A-201"] == "1230000.00"  # 10 250 x 120
    assert detail["missing_count"] == 0

    item = await inv.ok(
        "PUT",
        f"/price-lists/{draft['id']}/items/{detail['items'][0]['unit_id']}",
        json={"total_price": "1500000"},
    )
    assert item["is_manual"] is True
    assert item["price_per_m2"] == "12500.00"

    # Regenerating keeps the manual price unless told otherwise.
    detail = await inv.ok("POST", f"/price-lists/{draft['id']}/generate", json={"version": 1})
    manual = next(i for i in detail["items"] if i["is_manual"])
    assert manual["total_price"] == "1500000.00"

    live = await inv.ok("POST", f"/price-lists/{draft['id']}/activate", json={"version": 1})
    assert live["status"] == "active"
    assert live["effective_from"] == cairo_today().isoformat()
    assert live["approved_by_name"] == "مدير النظام"

    units = await inv.ok("GET", "/units", params={"project_id": project["id"], "sort": "code"})
    by_code = {u["code"]: u for u in units["items"]}
    assert manual["unit_code"] == "A-G01"
    assert by_code["A-G01"]["total_price"] == "1500000.00"  # the hand-set price went live
    assert by_code["A-201"]["total_price"] == "1230000.00"
    assert all(u["price_list_id"] == draft["id"] for u in units["items"])

    # Live lists are frozen.
    resp = await inv.http.patch(
        f"{API}/price-lists/{draft['id']}", headers=inv.h, json={"version": 2, "name": "جديد"}
    )
    assert resp.json()["code"] == "PRICE_LIST_NOT_DRAFT"

    # v2 copies v1, then replaces it; v1 is archived.
    v2 = await inv.ok(
        "POST",
        f"/projects/{project['id']}/price-lists",
        201,
        json={"name": "زيادة يناير", "copy_from_id": draft["id"]},
    )
    assert v2["number"] == 2
    assert v2["item_count"] == 6
    assert v2["rules"]["base_price_per_m2"] == "10000"
    await inv.ok("POST", f"/price-lists/{v2['id']}/activate", json={"version": 1})
    lists = await inv.ok("GET", f"/projects/{project['id']}/price-lists")
    assert [(pl["number"], pl["status"]) for pl in lists] == [(2, "active"), (1, "archived")]
    archived = lists[1]
    assert archived["effective_to"] == cairo_today().isoformat()  # same day: no gap/overlap

    audit = (
        await db_session.execute(
            select(AuditLog.after).where(
                AuditLog.entity_type == "price_lists", AuditLog.entity_id == v2["id"]
            )
        )
    ).scalars()
    assert any(a and a.get("archived") == [1] for a in audit)


async def test_new_units_get_the_active_price(inv: Inv) -> None:
    project, _, building = await inv.tree()
    await inv.bulk(building["id"], 1, 1, 1)
    draft = await inv.ok(
        "POST", f"/projects/{project['id']}/price-lists", 201, json={"name": "v1", "rules": RULES}
    )
    await inv.ok("POST", f"/price-lists/{draft['id']}/generate", json={"version": 1})
    await inv.ok("POST", f"/price-lists/{draft['id']}/activate", json={"version": 1})

    await inv.bulk(building["id"], 4, 4, 1)  # roof unit added after activation
    roof = (await inv.ok("GET", "/units", params={"q": "A-R01"}))["items"][0]
    assert roof["total_price"] == "1320000.00"  # (10 000 + 1 000) x 120
    assert roof["price_list_id"] == draft["id"]

    edited = await inv.ok(
        "PATCH", f"/units/{roof['id']}", json={"version": roof["version"], "area_m2": "100"}
    )
    assert edited["total_price"] == "1100000.00"


async def test_owner_share_units_are_not_priced(inv: Inv) -> None:
    plot, building, owner = await _partner_setup(inv)
    await inv.ok(
        "POST",
        f"/plots/{plot['id']}/partners",
        201,
        json={"land_owner_id": owner["id"], "owner_share_pct": "50"},
    )
    unit = (await inv.ok("GET", "/units", params={"q": "A-101"}))["items"][0]
    await inv.ok(
        "POST",
        f"/units/{unit['id']}/owner-share",
        json={"version": unit["version"], "land_owner_id": owner["id"]},
    )
    draft = await inv.ok(
        "POST",
        f"/projects/{plot['project_id']}/price-lists",
        201,
        json={"name": "v1", "rules": RULES},
    )
    detail = await inv.ok("POST", f"/price-lists/{draft['id']}/generate", json={"version": 1})
    assert [i["unit_code"] for i in detail["items"]] == ["A-102"]
    resp = await inv.http.put(
        f"{API}/price-lists/{draft['id']}/items/{unit['id']}",
        headers=inv.h,
        json={"total_price": "100000"},
    )
    assert resp.json()["code"] == "UNIT_NOT_AVAILABLE"
    await inv.ok("POST", f"/price-lists/{draft['id']}/activate", json={"version": 1})
    assert building["id"]


async def test_drafts_hidden_from_sales(
    inv: Inv, http: AsyncClient, make_user: UserFactory, auth_for: Auth
) -> None:
    project = await inv.project()
    draft = await inv.ok(
        "POST", f"/projects/{project['id']}/price-lists", 201, json={"name": "سري"}
    )
    agent = auth_for(await make_user(Role.SALES_AGENT))
    lists = (await http.get(f"{API}/projects/{project['id']}/price-lists", headers=agent)).json()
    assert lists == []
    assert (await http.get(f"{API}/price-lists/{draft['id']}", headers=agent)).status_code == 404
    director = auth_for(await make_user(Role.SALES_DIRECTOR))
    resp = await http.post(
        f"{API}/price-lists/{draft['id']}/generate", headers=director, json={"version": 1}
    )
    assert resp.json()["code"] == "PRICE_LIST_NO_RULES"


async def test_db_blocks_two_active_lists(inv: Inv, db_session: AsyncSession) -> None:
    has_gist = (
        await db_session.execute(text("SELECT 1 FROM pg_extension WHERE extname='btree_gist'"))
    ).first()
    if not has_gist:
        pytest.skip("btree_gist not installed in this local database")
    project = await inv.project()
    today = cairo_today()
    db_session.add_all(
        PriceList(
            project_id=project["id"],
            number=n,
            name=f"v{n}",
            status="active",
            effective_from=today - timedelta(days=n),
        )
        for n in (1, 2)
    )
    with pytest.raises(DBAPIError):
        async with db_session.begin_nested():
            await db_session.flush()


# ---------------- RBAC & grid ----------------


@pytest.mark.parametrize(
    ("role", "read", "manage", "price"),
    [
        (Role.ADMIN, 200, 201, 201),
        (Role.SALES_DIRECTOR, 200, 403, 201),
        (Role.SALES_AGENT, 200, 403, 403),
        (Role.FINANCE, 200, 403, 403),
        (Role.VIEWER, 200, 403, 403),
        (Role.BROKER, 403, 403, 403),
    ],
)
async def test_inventory_permissions(
    inv: Inv,
    http: AsyncClient,
    make_user: UserFactory,
    auth_for: Auth,
    role: Role,
    read: int,
    manage: int,
    price: int,
) -> None:
    project = await inv.project()
    headers = auth_for(await make_user(role))
    assert (await http.get(f"{API}/projects", headers=headers)).status_code == read
    resp = await http.post(
        f"{API}/projects",
        headers=headers,
        json={"code": "X1", "name_ar": "مشروع", "city": "السادات"},
    )
    assert resp.status_code == manage
    resp = await http.post(
        f"{API}/projects/{project['id']}/price-lists", headers=headers, json={"name": "v1"}
    )
    assert resp.status_code == price


async def test_availability_grid_and_summary(inv: Inv) -> None:
    project, _, building = await inv.tree()
    await inv.bulk(building["id"], 0, 4, 2)
    grid = await inv.ok("GET", f"/projects/{project['id']}/availability")
    floors = grid["buildings"][0]["floors"]
    assert [f["level"] for f in floors] == [4, 3, 2, 1, 0]  # top floor first
    assert [u["code"] for u in floors[-1]["units"]] == ["A-G01", "A-G02"]
    assert grid["units_by_status"]["available"] == 10

    summary = await inv.ok("GET", f"/projects/{project['id']}")
    assert summary["unit_count"] == 10
    listing = await inv.ok("GET", "/projects", params={"q": "اشبيليه"})  # normalised Arabic
    assert listing["total"] == 1


async def test_demo_seed_builds_both_projects(db_session: AsyncSession, admin: User) -> None:
    from scripts.seed_inventory import seed_inventory  # noqa: PLC0415

    await seed_inventory(db_session, admin.id)
    await seed_inventory(db_session, admin.id)  # idempotent
    rows = (
        await db_session.execute(
            text(
                "SELECT p.code, u.status::text, count(*) FROM units u "
                "JOIN projects p ON p.id = u.project_id GROUP BY 1, 2 ORDER BY 1, 2"
            )
        )
    ).all()
    assert [tuple(r) for r in rows] == [
        ("ESH-D4", "available", 32),
        ("ESH-D7", "available", 72),
        ("ESH-D7", "owner_share", 6),
    ]
    unpriced = await db_session.scalar(
        text("SELECT count(*) FROM units WHERE status = 'available' AND total_price IS NULL")
    )
    assert unpriced == 0
