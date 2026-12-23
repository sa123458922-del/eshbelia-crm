"""Payment plans, payments, cheques, penalties, waivers, refunds and statements (Phase 6)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import cairo_today
from app.core.permissions import Role
from app.modules.finance.overdue import run_overdue
from app.modules.finance.penalties import Policy, compute
from app.modules.users.models import User
from tests.conftest import UserFactory
from tests.integration.conftest import PHONE_B, Api
from tests.integration.test_sales import _err, _lead, _reserve, _unit, priced_units, with_plan

pytestmark = pytest.mark.integration

D = Decimal
TODAY = cairo_today()
YEAR = TODAY.year


@pytest.fixture
async def finance(make_user: UserFactory) -> User:
    return await make_user(Role.FINANCE, full_name_ar="المالية")


async def _statement(crm: Api, user: User, contract_id: str) -> Any:
    return await crm.ok(user, "GET", f"/contracts/{contract_id}/statement")


async def _pay(crm: Api, user: User, contract_id: str, amount: str, **kw: Any) -> Any:
    body = {"amount": amount, "method": "cash", **kw}
    return await crm.ok(user, "POST", f"/contracts/{contract_id}/payments", 201, json=body)


async def _signed(
    crm: Api, agent: User, unit: Any, lead: Any, lines: list[Any] | None = None
) -> Any:
    """A direct contract (no reservation) signed with ``lines`` or one line for the price."""
    contract = await crm.ok(
        agent, "POST", "/contracts", 201, json={"lead_id": lead["id"], "unit_id": unit["id"]}
    )
    if lines is None:
        contract = await with_plan(crm, agent, contract)
    else:
        await crm.ok(
            agent, "PUT", f"/contracts/{contract['id']}/payment-plan",
            json={"version": contract["version"], "start_date": TODAY.isoformat(),
                  "lines": lines},
        )  # fmt: skip
        contract = await crm.ok(agent, "GET", f"/contracts/{contract['id']}")
    return await crm.ok(
        agent, "POST", f"/contracts/{contract['id']}/sign", json={"version": contract["version"]}
    )


async def test_plan_templates(crm: Api, admin: User, teams: dict[str, Any]) -> None:
    (unit,) = await priced_units(crm, admin, n=1)
    other = await crm.ok(
        admin, "POST", "/projects", 201,
        json={"code": "SD8", "name_ar": "إشبيلية الثامن", "city": "مدينة السادات"},
    )  # fmt: skip
    body = {
        "name_ar": "١٠٪ مقدم وأقساط ربع سنوية", "plan_type": "installments",
        "down_payment_pct": "10", "installments_count": 12, "frequency": "quarterly",
        "first_due_offset_months": 3, "maintenance_deposit_pct": "5",
        "maintenance_due_offset_months": 24,
    }  # fmt: skip
    await _err(crm, teams["a1"], "POST", "/payment-plans", 403, json=body)
    plan = await crm.ok(admin, "POST", "/payment-plans", 201, json=body)
    assert plan["project_id"] is None
    assert await _err(crm, admin, "POST", "/payment-plans", 409, json=body) == "CODE_TAKEN"

    bad = {"name_ar": "مخصص", "plan_type": "custom",
           "items": [{"kind": "down_payment", "pct": "30", "offset_months": 0},
                     {"kind": "delivery", "pct": "60", "offset_months": 24}]}  # fmt: skip
    assert await _err(crm, admin, "POST", "/payment-plans", 422, json=bad) == "PLAN_INVALID"
    bad["items"][1]["pct"] = "70"  # type: ignore[index]
    custom = await crm.ok(
        admin, "POST", "/payment-plans", 201, json={**bad, "project_id": unit["project_id"]}
    )
    assert [i["seq"] for i in custom["items"]] == [1, 2]
    elsewhere = await crm.ok(
        admin, "POST", "/payment-plans", 201,
        json={"name_ar": "كاش", "plan_type": "cash", "project_id": other["id"]},
    )  # fmt: skip

    # A project sees its own plans and the global ones, never another project's.
    listed = await crm.ok(
        teams["a1"], "GET", "/payment-plans", params={"project_id": unit["project_id"]}
    )
    assert {p["id"] for p in listed["items"]} == {plan["id"], custom["id"]}

    preview = await crm.ok(
        teams["a1"], "POST", f"/payment-plans/{plan['id']}/preview",
        json={"net_price": "1000000", "start_date": "2027-01-31"},
    )  # fmt: skip
    assert preview["maintenance"] == "50000.00"
    assert preview["total"] == "1050000.00"
    assert len(preview["lines"]) == 14
    assert preview["lines"][1]["due_date"] == "2027-04-30"

    renamed = await crm.ok(
        admin, "PATCH", f"/payment-plans/{plan['id']}",
        json={"version": plan["version"], "name_ar": "أقساط ٣ سنوات", "installments_count": 0},
        expect=422,
    )  # fmt: skip
    assert renamed["code"] == "PLAN_INVALID"
    renamed = await crm.ok(
        admin, "PATCH", f"/payment-plans/{plan['id']}",
        json={"version": plan["version"], "name_ar": "أقساط ٣ سنوات"},
    )  # fmt: skip
    assert renamed["name_ar"] == "أقساط ٣ سنوات"
    await crm.ok(
        admin, "DELETE", f"/payment-plans/{elsewhere['id']}", 204,
        params={"version": elsewhere["version"]},
    )  # fmt: skip
    await _err(crm, admin, "GET", f"/payment-plans/{elsewhere['id']}", 404)


async def test_deposit_plan_payments_and_sold(
    crm: Api, admin: User, teams: dict[str, Any], finance: User
) -> None:
    (unit,) = await priced_units(crm, admin, n=1)
    agent = teams["a1"]
    lead = await _lead(crm, agent, unit["project_id"])
    reservation = await _reserve(
        crm, agent, unit, lead, deposit_method="bank_transfer", deposit_reference="TRX-1"
    )
    assert reservation["deposit_receipt_number"] == f"ESH-P-{YEAR}-000001"
    contract = await crm.ok(
        agent, "POST", "/contracts", 201, json={"reservation_id": reservation["id"]}
    )
    template = await crm.ok(
        admin, "POST", "/payment-plans", 201,
        json={"name_ar": "٢٠٪ مقدم وقسطين", "plan_type": "installments",
              "down_payment_pct": "20", "installments_count": 2, "frequency": "monthly",
              "maintenance_deposit_pct": "5", "maintenance_due_offset_months": 2},
    )  # fmt: skip
    preview = await crm.ok(
        agent, "POST", f"/contracts/{contract['id']}/payment-plan/preview",
        json={"template_id": template["id"], "start_date": TODAY.isoformat()},
    )  # fmt: skip
    assert [ln["amount"] for ln in preview["lines"]] == [
        "240000.00", "480000.00", "480000.00", "60000.00",
    ]  # fmt: skip

    # Lines that don't add up to the price are refused.
    code = await _err(
        crm, agent, "PUT", f"/contracts/{contract['id']}/payment-plan", 422,
        json={"version": contract["version"], "start_date": TODAY.isoformat(),
              "lines": [{"due_date": TODAY.isoformat(), "amount": "1000"}]},
    )  # fmt: skip
    assert code == "PLAN_INVALID"
    statement = await crm.ok(
        agent, "PUT", f"/contracts/{contract['id']}/payment-plan",
        json={"version": contract["version"], "template_id": template["id"],
              "start_date": TODAY.isoformat()},
    )  # fmt: skip
    assert statement["maintenance_deposit"] == "60000.00"  # 5% of the net price
    assert statement["plan"]["total_amount"] == "1260000.00"
    assert statement["can_edit_plan"] is True

    # A discount on the draft rebuilds a template plan.
    contract = await crm.ok(agent, "GET", f"/contracts/{contract['id']}")
    contract = await crm.ok(
        agent, "PATCH", f"/contracts/{contract['id']}",
        json={"version": contract["version"], "discount_amount": "12000"},
    )  # fmt: skip
    statement = await _statement(crm, agent, contract["id"])
    assert [i["amount"] for i in statement["installments"]] == [
        "237600.00", "475200.00", "475200.00", "60000.00",
    ]  # fmt: skip
    assert statement["plan"]["total_amount"] == "1248000.00"
    assert contract["can_sign"] is True

    signed = await crm.ok(
        agent, "POST", f"/contracts/{contract['id']}/sign", json={"version": contract["version"]}
    )
    statement = await _statement(crm, finance, contract["id"])
    assert statement["plan"]["penalty_policy"]["mode"] == "pct"
    first = statement["installments"][0]
    assert (first["paid_amount"], first["status"]) == ("50000.00", "partially_paid")
    (deposit,) = statement["payments"]
    assert deposit["contract_id"] == contract["id"]
    assert (deposit["method"], deposit["bank_reference"]) == ("bank_transfer", "TRX-1")
    assert statement["totals"]["outstanding"] == "1198000.00"
    assert statement["can_record"] is True
    code = await _err(
        crm, agent, "PUT", f"/contracts/{contract['id']}/payment-plan", 409,
        json={"version": signed["version"], "template_id": template["id"],
              "start_date": TODAY.isoformat()},
    )  # fmt: skip
    assert code == "PLAN_FROZEN"

    # Agents read money; Finance records it.
    await _err(crm, agent, "POST", f"/contracts/{contract['id']}/payments", 403,
               json={"amount": "1000", "method": "cash"})  # fmt: skip
    code = await _err(
        crm, finance, "POST", f"/contracts/{contract['id']}/payments", 422,
        json={"amount": "1", "method": "cash",
              "paid_on": (TODAY + timedelta(days=1)).isoformat()},
    )  # fmt: skip
    assert code == "VALIDATION_FAILED"
    payment = await _pay(crm, finance, contract["id"], "187600")
    assert payment["receipt_number"] == f"ESH-P-{YEAR}-000002"
    assert [(a["installment_seq"], a["amount"]) for a in payment["allocations"]] == [
        (1, "187600.00")
    ]
    resp = await crm.call(finance, "POST", f"/contracts/{contract['id']}/payments",
                          json={"amount": "2000000", "method": "cash"})  # fmt: skip
    assert resp.status_code == 422
    assert (resp.json()["code"], resp.json()["max"]) == ("PAYMENT_TOO_LARGE", "1010400.00")

    # The last pound makes the unit sold; reversing it makes it contracted again.
    last = await _pay(crm, finance, contract["id"], "1010400", method="instapay")
    assert len(last["allocations"]) == 3
    assert (await _unit(crm, admin, unit["id"]))["status"] == "sold"
    statement = await _statement(crm, agent, contract["id"])
    assert statement["fully_paid_at"] is not None
    assert statement["totals"]["outstanding"] == "0.00"

    await _err(crm, agent, "POST", f"/payments/{last['id']}/reverse", 403,
               json={"version": last["version"], "reason": "خطأ"})  # fmt: skip
    reversal = await crm.ok(
        finance, "POST", f"/payments/{last['id']}/reverse",
        json={"version": last["version"], "reason": "تحويل مكرر"},
    )  # fmt: skip
    assert (reversal["kind"], reversal["amount"]) == ("reversal", "-1010400.00")
    assert reversal["reversal_of_id"] == last["id"]
    assert sum(D(a["amount"]) for a in reversal["allocations"]) == D("-1010400")
    assert (await _unit(crm, admin, unit["id"]))["status"] == "contracted"
    statement = await _statement(crm, agent, contract["id"])
    assert statement["fully_paid_at"] is None
    assert statement["totals"]["outstanding"] == "1010400.00"
    reversed_row = next(p for p in statement["payments"] if p["id"] == last["id"])
    assert reversed_row["reversed_by_id"] == reversal["id"]
    code = await _err(crm, finance, "POST", f"/payments/{last['id']}/reverse", 409,
                      json={"version": last["version"], "reason": "مرة أخرى"})  # fmt: skip
    assert code == "PAYMENT_ALREADY_REVERSED"
    code = await _err(crm, finance, "POST", f"/payments/{reversal['id']}/reverse", 409,
                      json={"version": reversal["version"], "reason": "x"})  # fmt: skip
    assert code == "PAYMENT_NOT_REVERSIBLE"

    # Statement PDF in both languages.
    for lang in ("ar", "en"):
        resp = await crm.call(
            agent, "GET", f"/contracts/{contract['id']}/statement.pdf", params={"lang": lang}
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "application/pdf"
        assert resp.content.startswith(b"%PDF")

    # Money follows the lead's scope.
    await _err(crm, teams["b1"], "GET", f"/contracts/{contract['id']}/statement", 404)
    assert (await crm.ok(teams["b1"], "GET", "/payments"))["total"] == 0
    mine = await crm.ok(agent, "GET", "/payments", params={"contract_id": contract["id"]})
    assert mine["total"] == 4
    found = await crm.ok(finance, "GET", "/payments", params={"q": "TRX"})
    assert found["total"] == 0  # references aren't searched; receipt numbers are
    found = await crm.ok(finance, "GET", "/payments", params={"q": f"ESH-P-{YEAR}-000002"})
    assert [p["id"] for p in found["items"]] == [payment["id"]]
    assert found["items"][0]["contract_number"] == contract["contract_number"]


async def test_cheques_clear_and_bounce(
    crm: Api, admin: User, teams: dict[str, Any], finance: User
) -> None:
    (unit,) = await priced_units(crm, admin, n=1)
    agent = teams["a1"]
    lead = await _lead(crm, agent, unit["project_id"])
    contract = await crm.ok(
        agent, "POST", "/contracts", 201, json={"lead_id": lead["id"], "unit_id": unit["id"]}
    )
    contract = await with_plan(crm, agent, contract)
    # A plan typed line by line doesn't follow a price change: it must be set again.
    contract = await crm.ok(
        agent, "PATCH", f"/contracts/{contract['id']}",
        json={"version": contract["version"], "discount_amount": "1000"},
    )  # fmt: skip
    assert contract["sign_blocked_reason"] == "PLAN_OUT_OF_DATE"
    code = await _err(crm, agent, "POST", f"/contracts/{contract['id']}/sign", 409,
                      json={"version": contract["version"]})  # fmt: skip
    assert code == "PLAN_OUT_OF_DATE"
    contract = await with_plan(crm, agent, contract)
    await crm.ok(agent, "POST", f"/contracts/{contract['id']}/sign",
                 json={"version": contract["version"]})  # fmt: skip
    cid = contract["id"]

    # Default policy: a cheque counts when it clears.
    cheque = await _pay(crm, finance, cid, "300000", method="cheque", cheque_number="1001",
                        cheque_bank="البنك الأهلي",
                        cheque_due_date=(TODAY + timedelta(days=10)).isoformat())  # fmt: skip
    assert (cheque["cheque_status"], cheque["allocated"]) == ("pending", "0")
    statement = await _statement(crm, finance, cid)
    assert statement["totals"]["pending_cheques"] == "300000.00"
    assert statement["totals"]["outstanding"] == "1199000.00"
    resp = await crm.call(finance, "POST", f"/contracts/{cid}/payments",
                          json={"amount": "900000", "method": "cash"})  # fmt: skip
    assert resp.json()["max"] == "899000.00"
    code = await _err(crm, finance, "POST", f"/payments/{cheque['id']}/reverse", 409,
                      json={"version": cheque["version"], "reason": "x"})  # fmt: skip
    assert code == "PAYMENT_NOT_REVERSIBLE"
    code = await _err(crm, finance, "POST", f"/contracts/{cid}/payments", 422,
                      json={"amount": "5", "method": "cheque"})  # fmt: skip
    assert code == "VALIDATION_FAILED"  # a cheque needs its number

    cleared = await crm.ok(finance, "POST", f"/payments/{cheque['id']}/cheque",
                           json={"version": cheque["version"], "action": "clear"})  # fmt: skip
    assert (cleared["cheque_status"], cleared["allocated"]) == ("cleared", "300000.00")
    code = await _err(crm, finance, "POST", f"/payments/{cheque['id']}/cheque", 409,
                      json={"version": cleared["version"], "action": "bounce"})  # fmt: skip
    assert code == "CHEQUE_NOT_PENDING"

    # Counted on receipt instead: a bounce takes the money back.
    await crm.ok(admin, "PUT", "/settings/cheque_allocate_on", json={"value": "received"})
    second = await _pay(crm, finance, cid, "100000", method="cheque", cheque_number="1002")
    assert second["allocated"] == "100000.00"
    bounced = await crm.ok(
        finance, "POST", f"/payments/{second['id']}/cheque",
        json={"version": second["version"], "action": "bounce", "reason": "رصيد غير كاف"},
    )  # fmt: skip
    assert (bounced["cheque_status"], bounced["allocated"]) == ("bounced", "0.00")
    statement = await _statement(crm, finance, cid)
    assert statement["installments"][0]["paid_amount"] == "300000.00"
    listed = await crm.ok(finance, "GET", "/payments", params={"cheque_status": "bounced"})
    assert [p["id"] for p in listed["items"]] == [second["id"]]


async def test_late_penalties_waivers_and_collections(
    crm: Api, admin: User, teams: dict[str, Any], finance: User, db_session: AsyncSession
) -> None:
    (unit,) = await priced_units(crm, admin, n=1)
    agent = teams["a1"]
    lead = await _lead(crm, agent, unit["project_id"])
    late = TODAY - timedelta(days=60)
    lines = [
        {"kind": "down_payment", "due_date": late.isoformat(), "amount": "600000"},
        {"kind": "installment", "due_date": (TODAY + timedelta(days=30)).isoformat(),
         "amount": "600000"},
    ]  # fmt: skip
    contract = await _signed(crm, agent, unit, lead, lines)
    cid = contract["id"]

    # Default policy: 1.5% a month after 15 days' grace, capped at 10%.
    policy = Policy(mode="pct", rate=D("1.5"), period="month", grace_days=15,
                    cap_pct_of_installment=D(10))  # fmt: skip
    expected = compute(D(600000), late, [], policy, TODAY)
    assert expected == D("13500.00")  # 45 days at 300 a day
    statement = await _statement(crm, finance, cid)
    first = statement["installments"][0]
    assert (first["status"], first["penalty_outstanding"]) == ("overdue", "13500.00")
    (penalty,) = statement["charges"]
    assert (penalty["kind"], penalty["installment_seq"]) == ("late_penalty", 1)
    assert statement["totals"]["overdue"] == "600000.00"

    # The job recomputes: running it again changes nothing; ten days on, it grows.
    run = await crm.ok(finance, "POST", "/collections/run-overdue")
    assert (run["contracts"], run["penalties_changed"]) == (1, 0)
    later = await run_overdue(db_session, datetime.now(UTC), today=TODAY + timedelta(days=10))
    assert later.penalties_changed == 1
    statement = await _statement(crm, finance, cid)
    assert statement["charges"][0]["amount"] == str(
        compute(D(600000), late, [], policy, TODAY + timedelta(days=10))
    )
    # Recomputed from the history alone: back on today's date it is 45 days' worth again.
    await run_overdue(db_session, datetime.now(UTC), today=TODAY)
    penalty = (await _statement(crm, finance, cid))["charges"][0]
    assert penalty["amount"] == "13500.00"

    # Collections: overdue first, with the client and the penalty.
    rows = await crm.ok(finance, "GET", "/collections", params={"status": "overdue"})
    (row,) = rows["items"]
    assert (row["contract_number"], row["days_overdue"]) == (contract["contract_number"], 60)
    assert row["contact_name_ar"] == "محمد أحمد"
    summary = await crm.ok(finance, "GET", "/collections/summary")
    assert (summary["overdue_count"], summary["overdue_amount"]) == (1, "600000.00")
    assert summary["penalties_outstanding"] == "13500.00"
    assert (await crm.ok(teams["b1"], "GET", "/collections"))["total"] == 0

    # Waivers: Finance only, with a reason, never more than is owed; audited.
    await _err(crm, agent, "POST", f"/charges/{penalty['id']}/waive", 403,
               json={"version": penalty["version"], "reason": "عميل مميز"})  # fmt: skip
    code = await _err(
        crm,
        finance,
        "POST",
        f"/charges/{penalty['id']}/waive",
        422,
        json={"version": penalty["version"], "amount": "20000", "reason": "x"},
    )
    assert code == "WAIVE_TOO_LARGE"
    waived = await crm.ok(
        finance, "POST", f"/charges/{penalty['id']}/waive",
        json={"version": penalty["version"], "amount": "3500", "reason": "تأخير من البنك"},
    )  # fmt: skip
    assert (waived["waived_amount"], waived["outstanding"], waived["status"]) == (
        "3500.00", "10000.00", "open",
    )  # fmt: skip
    assert waived["waived_by_name"] == "المالية"
    logged = await db_session.scalar(
        text("SELECT reason FROM audit_logs WHERE entity_type = 'contract_charges' "
             "AND entity_id = :i"),
        {"i": penalty["id"]},
    )  # fmt: skip
    assert logged == "تأخير من البنك"

    # An admin fee, then everything paid: installments first, then the charges.
    fee = await crm.ok(
        finance, "POST", f"/contracts/{cid}/charges", 201,
        json={"kind": "admin_fee", "amount": "5000", "due_date": TODAY.isoformat(),
              "description": "رسوم إصدار"},
    )  # fmt: skip
    assert fee["status"] == "open"
    paid = await _pay(crm, finance, cid, "1215000")
    kinds = [(a["installment_seq"], a["charge_kind"]) for a in paid["allocations"]]
    assert kinds == [(1, None), (2, None), (None, "late_penalty"), (None, "admin_fee")]
    statement = await _statement(crm, finance, cid)
    assert statement["totals"]["outstanding"] == "0.00"
    assert [c["status"] for c in statement["charges"]] == ["paid", "paid"]
    assert (await _unit(crm, admin, unit["id"]))["status"] == "sold"
    # Paid: the penalty stops growing, and what was paid or waived is never taken back.
    await run_overdue(db_session, datetime.now(UTC), today=TODAY + timedelta(days=40))
    assert (await _statement(crm, finance, cid))["charges"][0]["amount"] == "13500.00"


async def test_deposit_refunds(crm: Api, admin: User, teams: dict[str, Any], finance: User) -> None:
    first, second = await priced_units(crm, admin, n=2)
    agent = teams["a1"]
    lead = await _lead(crm, agent, first["project_id"])
    reservation = await _reserve(crm, agent, first, lead)
    other_lead = await _lead(crm, agent, first["project_id"], phone=PHONE_B)
    active = await _reserve(crm, agent, second, other_lead)

    code = await _err(crm, finance, "POST", f"/reservations/{active['id']}/refund", 409,
                      json={"amount": "1000", "method": "cash", "reason": "x"})  # fmt: skip
    assert code == "REFUND_NOT_ALLOWED"
    await crm.ok(agent, "POST", f"/reservations/{reservation['id']}/cancel",
                 json={"version": reservation["version"], "reason": "تراجع العميل"})  # fmt: skip
    await _err(crm, agent, "POST", f"/reservations/{reservation['id']}/refund", 403,
               json={"amount": "1000", "method": "cash", "reason": "x"})  # fmt: skip
    resp = await crm.call(
        finance,
        "POST",
        f"/reservations/{reservation['id']}/refund",
        json={"amount": "60000", "method": "cash", "reason": "x"},
    )
    assert (resp.status_code, resp.json()["code"], resp.json()["max"]) == (
        422, "REFUND_TOO_LARGE", "50000.00",
    )  # fmt: skip
    refund = await crm.ok(
        finance, "POST", f"/reservations/{reservation['id']}/refund", 201,
        json={"amount": "30000", "method": "bank_transfer", "reason": "رد العربون بعد خصم"},
    )  # fmt: skip
    assert (refund["kind"], refund["amount"]) == ("refund", "-30000.00")
    assert refund["reservation_number"] == reservation["reservation_number"]
    after = await crm.ok(agent, "GET", f"/reservations/{reservation['id']}")
    assert after["deposit_refunded"] == "30000.00"
    resp = await crm.call(
        finance,
        "POST",
        f"/reservations/{reservation['id']}/refund",
        json={"amount": "30000", "method": "cash", "reason": "x"},
    )
    assert resp.json()["max"] == "20000.00"
    # A refund entered by mistake is reversed like any payment.
    back = await crm.ok(finance, "POST", f"/payments/{refund['id']}/reverse",
                        json={"version": refund["version"], "reason": "خطأ"})  # fmt: skip
    assert back["amount"] == "30000.00"
    after = await crm.ok(agent, "GET", f"/reservations/{reservation['id']}")
    assert after["deposit_refunded"] == "0.00"


async def test_statement_of_a_draft(crm: Api, admin: User, teams: dict[str, Any]) -> None:
    (unit,) = await priced_units(crm, admin, n=1)
    agent = teams["a1"]
    lead = await _lead(crm, agent, unit["project_id"])
    reservation = await _reserve(crm, agent, unit, lead)
    contract = await crm.ok(
        agent, "POST", "/contracts", 201, json={"reservation_id": reservation["id"]}
    )
    statement = await _statement(crm, agent, contract["id"])
    assert statement["plan"] is None
    assert statement["can_record"] is False
    assert [p["amount"] for p in statement["payments"]] == ["50000.00"]  # the deposit
    assert statement["totals"]["outstanding"] == "0"
    code = await _err(
        crm,
        teams["viewer"],
        "PUT",
        f"/contracts/{contract['id']}/payment-plan",
        403,
        json={
            "version": 1,
            "start_date": "2027-01-01",
            "lines": [{"due_date": "2027-01-01", "amount": "1"}],
        },
    )
    assert code == "PERMISSION_DENIED"
    assert date.fromisoformat(statement["as_of"]) == TODAY
