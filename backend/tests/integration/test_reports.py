"""Phase 10: dashboards and Excel exports, each within the caller's data scope."""

from __future__ import annotations

import uuid
from datetime import timedelta
from io import BytesIO
from typing import Any

import pytest
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import cairo_today
from app.core.permissions import Role
from app.modules.audit.models import AuditLog
from app.modules.reports.service import add_months
from app.modules.users.models import User
from tests.conftest import UserFactory
from tests.integration.conftest import PHONE_B, Api
from tests.integration.test_brokers import PHONE_C, _agent, _broker_user, _company
from tests.integration.test_finance import _pay, _signed
from tests.integration.test_pipeline_activities import _move, _reason
from tests.integration.test_sales import _err, _lead, priced_units

pytestmark = pytest.mark.integration

TODAY = cairo_today()
MONTH = TODAY.replace(day=1).isoformat()


@pytest.fixture
async def finance(make_user: UserFactory) -> User:
    return await make_user(Role.FINANCE, full_name_ar="المالية")


async def _sales_world(crm: Api, admin: User, teams: dict[str, Any], finance: User) -> Any:
    """Three leads this month:

    - a1 (team 1), walk-in, at the project: signed for 1 200 000, 100 000 paid. Its plan has
      400 000 due 60 days ago (overdue), 400 000 due today and 400 000 in a month.
    - b1 (team 2), walk-in, at the project: contacted, then lost (price too high).
    - a2 (team 1), website, no project: still new.
    """
    unit, _ = await priced_units(crm, admin)
    a1, a2, b1 = teams["a1"], teams["a2"], teams["b1"]
    won = await _lead(crm, a1, unit["project_id"])
    lines = [
        {"kind": "down_payment", "due_date": (TODAY - timedelta(days=60)).isoformat(),
         "amount": "400000"},
        {"kind": "installment", "due_date": TODAY.isoformat(), "amount": "400000"},
        {"kind": "installment", "due_date": (TODAY + timedelta(days=30)).isoformat(),
         "amount": "400000"},
    ]  # fmt: skip
    contract = await _signed(crm, a1, unit, won, lines)
    await _pay(crm, finance, contract["id"], "100000")

    lost = await _lead(crm, b1, unit["project_id"], phone=PHONE_B)
    lost = await _move(crm, b1, lost, "contacted")
    await _move(crm, b1, lost, "lost", lost_reason_id=await _reason(crm, b1))

    await crm.lead(
        a2, source="website", contact={"full_name_ar": "سعيد", "phones": [{"phone": PHONE_C}]}
    )
    return unit, contract


async def test_sales_report(crm: Api, admin: User, teams: dict[str, Any], finance: User) -> None:
    unit, _ = await _sales_world(crm, admin, teams, finance)
    a1, director = teams["a1"], teams["director"]

    report = await crm.ok(director, "GET", "/reports/sales")
    # By default: the last 12 months, from the first of the month.
    assert report["period"] == {
        "date_from": add_months(TODAY, -11).isoformat(),
        "date_to": TODAY.isoformat(),
    }
    assert len(report["monthly"]) == 12
    totals = report["totals"]
    assert (totals["leads"], totals["open_leads"], totals["won"], totals["lost"]) == (3, 1, 1, 1)
    assert totals["conversion_pct"] == "33.3"
    assert (totals["contracts"], totals["contracted"]) == (1, "1200000.00")
    assert totals["average_deal"] == "1200000.00"
    assert totals["collected"] == "100000.00"
    assert totals["cancelled_contracts"] == 0

    by_source = {r["source"]: (r["leads"], r["won"]) for r in report["by_source"]}
    assert by_source == {"walk_in": (2, 1), "website": (1, 0)}
    # Each lead counts at the furthest stage it reached: the won lead passed every stage,
    # even those it skipped; lost isn't a stage of the funnel.
    funnel = {r["stage"]: r["reached"] for r in report["funnel"]}
    assert funnel == {
        "new": 3, "contacted": 2, "qualified": 1, "site_visit": 1, "negotiation": 1,
        "reservation": 1, "contract": 1, "won": 1,
    }  # fmt: skip
    assert report["funnel"][1]["pct_of_previous"] == "66.7"
    assert [r["leads"] for r in report["lost_reasons"]] == [1]

    this_month = next(m for m in report["monthly"] if m["month"] == MONTH)
    assert (this_month["contracts"], this_month["contracted"], this_month["collected"]) == (
        1, "1200000.00", "100000.00",
    )  # fmt: skip
    assert report["monthly"][-1]["month"] == MONTH

    top = report["agents"][0]
    assert top["user_id"] == str(a1.id)
    assert (top["leads"], top["won"], top["contracts"], top["contracted"], top["collected"]) == (
        1, 1, 1, "1200000.00", "100000.00",
    )  # fmt: skip
    assert {a["user_id"] for a in report["agents"]} == {
        str(teams[k].id) for k in ("a1", "a2", "b1")
    }

    # Scope: an agent sees their own, a manager their team, the director everything.
    mine = await crm.ok(a1, "GET", "/reports/sales")
    assert (mine["totals"]["leads"], mine["totals"]["contracts"]) == (1, 1)
    assert [a["user_id"] for a in mine["agents"]] == [str(a1.id)]
    team1 = await crm.ok(teams["m1"], "GET", "/reports/sales")
    assert (team1["totals"]["leads"], team1["totals"]["lost"]) == (2, 0)
    team2 = await crm.ok(teams["m2"], "GET", "/reports/sales")
    assert (team2["totals"]["leads"], team2["totals"]["contracts"]) == (1, 0)

    # Filters: team, project, period.
    by_team = await crm.ok(
        director, "GET", "/reports/sales", params={"team_id": str(teams["t2"].id)}
    )
    assert by_team["totals"]["leads"] == 1
    by_project = await crm.ok(
        director, "GET", "/reports/sales", params={"project_id": unit["project_id"]}
    )
    assert (by_project["totals"]["leads"], by_project["totals"]["contracts"]) == (2, 1)
    last_year = TODAY.replace(year=TODAY.year - 1)
    old = await crm.ok(
        director, "GET", "/reports/sales",
        params={"date_from": last_year.replace(month=1, day=1).isoformat(),
                "date_to": last_year.replace(month=12, day=31).isoformat()},
    )  # fmt: skip
    assert (old["totals"]["leads"], old["totals"]["contracted"], len(old["monthly"])) == (
        0, "0.00", 12,
    )  # fmt: skip
    assert old["totals"]["conversion_pct"] is None
    assert old["agents"] == []

    backwards = {"date_from": TODAY.isoformat(), "date_to": last_year.isoformat()}
    assert await _err(crm, director, "GET", "/reports/sales", 422, params=backwards) == (
        "REPORT_PERIOD_INVALID"
    )
    too_long = {"date_from": "2020-01-01", "date_to": TODAY.isoformat()}
    assert await _err(crm, director, "GET", "/reports/sales", 422, params=too_long) == (
        "REPORT_PERIOD_INVALID"
    )


async def test_inventory_collections_and_overview(
    crm: Api, admin: User, teams: dict[str, Any], finance: User
) -> None:
    unit, contract = await _sales_world(crm, admin, teams, finance)
    a1, b1 = teams["a1"], teams["b1"]

    inventory = await crm.ok(b1, "GET", "/reports/inventory")
    totals = inventory["totals"]
    assert (totals["total"], totals["available"], totals["contracted"]) == (2, 1, 1)
    assert (totals["available_value"], totals["sold_value"]) == ("1200000.00", "1200000.00")
    (project,) = inventory["projects"]
    assert project["project_id"] == unit["project_id"]
    (row,) = inventory["rows"]
    assert (row["unit_type"], row["total"]) == ("apartment", 2)
    none = await crm.ok(b1, "GET", "/reports/inventory", params={"project_id": str(uuid.uuid4())})
    assert none["totals"]["total"] == 0

    report = await crm.ok(finance, "GET", "/reports/collections")
    t = report["totals"]
    # The 100 000 paid went to the oldest installment.
    assert (t["due_this_month"], t["paid_this_month"], t["month_rate_pct"]) == (
        "400000.00", "0.00", "0.0",
    )  # fmt: skip
    assert (t["due_to_date"], t["paid_to_date"], t["collection_rate_pct"]) == (
        "800000.00", "100000.00", "12.5",
    )  # fmt: skip
    assert (t["overdue_count"], t["overdue_amount"]) == (1, "300000.00")
    assert t["received_this_month"] == "100000.00"
    aging = {a["bucket"]: (a["installments"], a["amount"]) for a in report["aging"]}
    assert aging["31_60"] == (1, "300000.00")
    assert aging["1_30"] == aging["61_90"] == aging["91_plus"] == (0, "0.00")
    (late,) = report["overdue_contracts"]
    assert (late["contract_id"], late["amount"], late["days_overdue"]) == (
        contract["id"], "300000.00", 60,
    )  # fmt: skip
    months = {m["month"]: m for m in report["monthly"]}
    assert months[MONTH]["due"] == "400000.00"
    assert months[MONTH]["rate_pct"] == "0.0"
    assert report["monthly"][-1]["rate_pct"] is None  # still to come
    assert len(report["monthly"]) == 12

    # Another team's manager sees none of it.
    other = await crm.ok(teams["m2"], "GET", "/reports/collections")
    assert (other["totals"]["due_to_date"], other["overdue_contracts"]) == ("0.00", [])
    assert other["totals"]["collection_rate_pct"] is None

    overview = await crm.ok(a1, "GET", "/reports/overview")
    assert overview["as_of"] == TODAY.isoformat()
    assert (overview["leads_open"], overview["leads_new_this_month"]) == (0, 1)
    assert (overview["contracts_this_month"], overview["contracted_this_month"]) == (
        1, "1200000.00",
    )  # fmt: skip
    assert (overview["overdue_count"], overview["units_available"]) == (1, 1)
    everyone = await crm.ok(teams["director"], "GET", "/reports/overview")
    assert (everyone["leads_open"], everyone["leads_new_this_month"]) == (1, 3)


async def test_excel_exports(
    crm: Api,
    admin: User,
    teams: dict[str, Any],
    finance: User,
    make_user: UserFactory,
    db_session: AsyncSession,
) -> None:
    unit, contract = await _sales_world(crm, admin, teams, finance)
    director = teams["director"]

    resp = await crm.call(director, "GET", "/reports/sales.xlsx", params={"lang": "ar"})
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert 'filename="eshbelia-sales-ar-' in resp.headers["content-disposition"]
    book = load_workbook(BytesIO(resp.content))
    assert book.sheetnames[0] == "الملخص"
    assert all(ws.sheet_view.rightToLeft for ws in book.worksheets)
    contracts = book.worksheets[-1]
    assert contracts.cell(5, 1).value == contract["contract_number"]
    assert contracts.cell(5, 11).value == 1200000

    resp = await crm.call(
        director, "GET", "/reports/sales.xlsx",
        params={"lang": "en", "project_id": unit["project_id"], "team_id": str(teams["t1"].id)},
    )  # fmt: skip
    book = load_workbook(BytesIO(resp.content))
    summary = book["Summary"]
    assert not summary.sheet_view.rightToLeft
    assert "Project: إشبيلية السابع" in str(summary.cell(2, 1).value)
    assert "Team: فريق 1" in str(summary.cell(2, 1).value)
    assert summary.cell(4, 2).value == 1  # team 1's leads at the project

    resp = await crm.call(finance, "GET", "/reports/collections.xlsx", params={"lang": "en"})
    book = load_workbook(BytesIO(resp.content))
    assert book.sheetnames == ["Summary", "Aging", "Monthly", "Overdue contracts"]
    assert book["Overdue contracts"].cell(5, 6).value == 300000
    resp = await crm.call(finance, "GET", "/reports/inventory.xlsx")
    book = load_workbook(BytesIO(resp.content))
    assert book.sheetnames == ["حسب المشروع", "حسب نوع الوحدة", "الوحدات المتاحة"]
    assert book["الوحدات المتاحة"].max_row == 5  # one available unit under the header

    # Every download is audited.
    exports = (await db_session.scalars(select(AuditLog).where(AuditLog.action == "export"))).all()
    assert sorted(e.after["report"] for e in exports if e.after) == [
        "collections", "inventory", "sales", "sales",
    ]  # fmt: skip
    assert {e.actor_user_id for e in exports} == {director.id, finance.id}

    # Agents and viewers read reports but can't export them; brokers have neither.
    viewer, agent = teams["viewer"], teams["a1"]
    await crm.ok(viewer, "GET", "/reports/sales")
    for user in (viewer, agent):
        assert await _err(crm, user, "GET", "/reports/sales.xlsx", 403) == "PERMISSION_DENIED"
    broker = await _broker_user(
        make_user, await _agent(crm, admin, await _company(crm, admin), "01512345678")
    )
    assert await _err(crm, broker, "GET", "/reports/overview", 403) == "PERMISSION_DENIED"
