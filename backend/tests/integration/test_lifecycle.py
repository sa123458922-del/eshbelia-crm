"""Contract cancellation with refunds and clawback, transfer (تنازل) and handover (Phase 8)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import cairo_today
from app.core.permissions import Role
from app.modules.users.models import User
from tests.conftest import UserFactory
from tests.integration.conftest import PHONE_B, Api
from tests.integration.test_brokers import PHONE_C, _agent, _broker_contract, _company
from tests.integration.test_finance import _pay, _signed, _statement
from tests.integration.test_sales import _err, _lead, _unit, priced_units

pytestmark = pytest.mark.integration

D = Decimal
TODAY = cairo_today()


@pytest.fixture
async def finance(make_user: UserFactory) -> User:
    return await make_user(Role.FINANCE, full_name_ar="المالية")


async def _reason_id(crm: Api, user: User, code: str = "client_request") -> str:
    reasons = await crm.ok(user, "GET", "/cancellation-reasons")
    return str(next(r["id"] for r in reasons if r["code"] == code))


async def _contract(crm: Api, user: User, contract_id: str) -> Any:
    return await crm.ok(user, "GET", f"/contracts/{contract_id}")


async def _lifecycle(crm: Api, user: User, contract_id: str) -> Any:
    return await crm.ok(user, "GET", f"/contracts/{contract_id}/lifecycle")


async def _request_cancel(
    crm: Api, user: User, contract_id: str, expect: int = 201, **kw: Any
) -> Any:
    contract = await _contract(crm, user, contract_id)
    body = {
        "contract_version": contract["version"],
        "reason_id": await _reason_id(crm, user),
        "reason_notes": "العميل سافر",
        **kw,
    }
    return await crm.call(user, "POST", f"/contracts/{contract_id}/cancellations", json=body)


async def test_cancellation_refunds_and_clawback(
    crm: Api,
    admin: User,
    teams: dict[str, Any],
    finance: User,
    db_session: AsyncSession,
) -> None:
    agent, director = teams["a1"], teams["director"]
    unit, _ = await priced_units(crm, admin)
    company = await _company(crm, admin)
    sami = await _agent(crm, admin, company, PHONE_C)
    await crm.ok(
        admin, "POST", "/commission-rules", 201,
        json={"project_id": unit["project_id"], "rate_pct": "2", "effective_from": "2026-01-01"},
    )  # fmt: skip
    lead = await crm.lead(
        agent, source="broker", broker_company_id=company["id"], broker_agent_id=sami["id"],
        interest_project_id=unit["project_id"],
    )  # fmt: skip
    contract = await _broker_contract(crm, agent, unit, lead, down="300000")
    cid = contract["id"]
    await _pay(crm, finance, cid, "300000")
    # The broker was already paid: cancelling must claw the commission back.
    commission = await crm.ok(agent, "GET", f"/contracts/{cid}/commission")
    commission = await crm.ok(
        finance, "POST", f"/commissions/{commission['id']}/approve",
        json={"version": commission["version"]},
    )  # fmt: skip
    commission = await crm.ok(
        finance, "POST", f"/commissions/{commission['id']}/pay",
        json={"version": commission["version"], "paid_on": TODAY.isoformat(),
              "payment_reference": "TRX-1"},
    )  # fmt: skip
    assert commission["status"] == "paid"

    quote = await crm.ok(agent, "GET", f"/contracts/{cid}/cancellation-quote")
    assert (quote["total_paid"], quote["penalty_pct"], quote["refund_amount"]) == (
        "300000.00", "10.00", "270000.00",
    )  # fmt: skip
    assert quote["blocked_reason"] is None
    life = await _lifecycle(crm, agent, cid)
    assert life["can_request_cancellation"] is True
    assert life["can_handover"] is False  # agents don't hand over

    # A viewer may not ask; the agent may.
    await _err(
        crm, teams["viewer"], "POST", f"/contracts/{cid}/cancellations", 403,
        json={"contract_version": 1, "reason_id": await _reason_id(crm, admin)},
    )  # fmt: skip
    resp = await _request_cancel(crm, agent, cid)
    assert resp.status_code == 201, resp.text
    cancellation = resp.json()
    assert cancellation["status"] == "pending_approval"
    assert (cancellation["penalty_amount"], cancellation["refund_amount"]) == (
        "30000.00", "270000.00",
    )  # fmt: skip
    assert cancellation["can_decide"] is False  # the requester can't decide
    assert cancellation["can_withdraw"] is True
    assert (await _contract(crm, agent, cid))["status"] == "cancellation_pending"
    assert (await _unit(crm, agent, unit["id"]))["status"] == "contracted"  # still occupied

    # Meanwhile: no receipts, no second request, and it is in the approvals inbox.
    code = await _err(
        crm, finance, "POST", f"/contracts/{cid}/payments", 409,
        json={"amount": "1000", "method": "cash"},
    )  # fmt: skip
    assert code == "CONTRACT_CANCELLATION_PENDING"
    resp = await _request_cancel(crm, agent, cid)
    assert (resp.status_code, resp.json()["code"]) == (409, "CONTRACT_CANCELLATION_PENDING")
    inbox = await crm.ok(
        director, "GET", "/approvals", params={"status": "pending", "kind": "contract_cancellation"}
    )
    (request,) = inbox["items"]
    assert request["cancellation_id"] == cancellation["id"]
    assert request["can_decide"] is True
    code = await _err(
        crm, director, "POST", f"/approvals/{request['id']}/approve", 409,
        json={"version": request["version"]},
    )  # fmt: skip
    assert code == "APPROVAL_KIND_MISMATCH"
    await _err(
        crm, teams["m1"], "POST", f"/cancellations/{cancellation['id']}/approve", 403,
        json={"version": cancellation["version"]},
    )  # fmt: skip
    code = await _err(
        crm, director, "POST", f"/cancellations/{cancellation['id']}/approve", 422,
        json={"version": cancellation["version"], "refund_amount": "300000.01"},
    )  # fmt: skip
    assert code == "REFUND_TOO_LARGE"

    # The director lowers the deduction to 5% and approves.
    cancellation = await crm.ok(
        director, "POST", f"/cancellations/{cancellation['id']}/approve",
        json={"version": cancellation["version"], "penalty_pct": "5", "notes": "عميل قديم"},
    )  # fmt: skip
    assert cancellation["status"] == "approved"
    assert (cancellation["penalty_amount"], cancellation["refund_amount"]) == (
        "15000.00", "285000.00",
    )  # fmt: skip
    assert cancellation["decided_by_name"] == "المدير العام"
    assert cancellation["can_refund"] is False  # directors don't record payments
    contract = await _contract(crm, agent, cid)
    assert contract["status"] == "cancelled"
    assert contract["cancel_reason"].startswith("رغبة العميل")
    assert (await _unit(crm, agent, unit["id"]))["status"] == "available"
    lead_now = await crm.ok(agent, "GET", f"/leads/{lead['id']}")
    assert lead_now["stage"] == "lost"
    lost = await crm.ok(agent, "GET", "/lost-reasons", params={"include_inactive": True})
    system = next(r for r in lost if r["code"] == "contract_cancelled")
    assert lead_now["lost_reason_id"] == system["id"]
    statement = await _statement(crm, finance, cid)
    assert [i["status"] for i in statement["installments"]] == ["paid", "cancelled"]
    assert statement["can_record"] is False
    commission = await crm.ok(finance, "GET", f"/commissions/{commission['id']}")
    assert commission["status"] == "clawback_due"
    assert commission["clawback_due_at"] is not None

    # The unit can be sold again straight away.
    other = await _lead(crm, teams["a2"], unit["project_id"], PHONE_B)
    await crm.ok(
        teams["a2"], "POST", "/holds", 201, json={"unit_id": unit["id"], "lead_id": other["id"]}
    )

    # Refunds: split, never more than owed; a reversed refund reopens the balance.
    url = f"/cancellations/{cancellation['id']}/refunds"
    await _err(crm, agent, "POST", url, 403, json={"amount": "1", "method": "cash"})
    cancellation = await crm.ok(
        finance, "POST", url, 201,
        json={"amount": "200000", "method": "cheque", "cheque_number": "778899"},
    )  # fmt: skip
    assert (cancellation["refunded_amount"], cancellation["status"]) == ("200000.00", "approved")
    code = await _err(crm, finance, "POST", url, 422, json={"amount": "85000.01", "method": "cash"})
    assert code == "REFUND_TOO_LARGE"
    cancellation = await crm.ok(
        finance, "POST", url, 201, json={"amount": "85000", "method": "bank_transfer"}
    )
    assert (cancellation["refunded_amount"], cancellation["status"]) == ("285000.00", "refunded")
    assert [r["amount"] for r in cancellation["refunds"]] == ["-200000.00", "-85000.00"]
    code = await _err(crm, finance, "POST", url, 409, json={"amount": "1", "method": "cash"})
    assert code == "REFUND_NOT_ALLOWED"
    first_refund = cancellation["refunds"][0]
    await crm.ok(
        finance, "POST", f"/payments/{first_refund['id']}/reverse",
        json={"version": first_refund["version"], "reason": "شيك لم يُسلَّم"},
    )  # fmt: skip
    cancellation = await crm.ok(finance, "GET", f"/cancellations/{cancellation['id']}")
    assert (cancellation["refunded_amount"], cancellation["status"]) == ("85000.00", "approved")
    assert cancellation["refunds"][0]["reversed_by_id"] is not None

    # The contract's receipts can't be reversed any more: the refund settles them.
    payments = await crm.ok(finance, "GET", "/payments", params={"contract_id": cid})
    receipt = next(p for p in payments["items"] if p["kind"] == "receipt")
    code = await _err(
        crm, finance, "POST", f"/payments/{receipt['id']}/reverse", 409,
        json={"version": receipt["version"], "reason": "x"},
    )  # fmt: skip
    assert code == "PAYMENT_NOT_REVERSIBLE"

    # Finance records the clawback.
    commission = await crm.ok(
        finance, "POST", f"/commissions/{commission['id']}/clawback",
        json={"version": commission["version"], "clawed_back_on": TODAY.isoformat(),
              "clawback_reference": "CB-9"},
    )  # fmt: skip
    assert commission["status"] == "clawed_back"

    # Listing, audit and the database guard against a refund with no cancellation.
    listed = await crm.ok(finance, "GET", "/cancellations", params={"status": "approved"})
    assert [c["id"] for c in listed["items"]] == [cancellation["id"]]
    assert listed["items"][0]["contract_number"] == contract["contract_number"]
    audited = await db_session.scalar(
        text(
            "SELECT count(*) FROM audit_logs WHERE entity_type = 'contracts' "
            "AND entity_id = :id AND action = 'state_change'"
        ),
        {"id": cid},
    )
    assert audited == 2
    with pytest.raises(Exception, match="contract_refund_has_cancellation"):
        await db_session.execute(
            text(
                "INSERT INTO payments (receipt_number, kind, contact_id, contract_id, amount, "
                "paid_on, method) SELECT 'X-1', 'refund', contact_id, id, -1, current_date, "
                "'cash' FROM contracts WHERE id = :id"
            ),
            {"id": cid},
        )
    await db_session.rollback()


async def test_cancellation_reject_withdraw_and_blockers(
    crm: Api, admin: User, teams: dict[str, Any], finance: User
) -> None:
    agent, director = teams["a1"], teams["director"]
    first, second = await priced_units(crm, admin)
    lead = await _lead(crm, agent, first["project_id"])
    contract = await _broker_contract(crm, agent, first, lead)
    cid = contract["id"]

    # A pending cheque blocks the request until it clears or bounces.
    cheque = await _pay(crm, finance, cid, "50000", method="cheque", cheque_number="1001")
    assert (await crm.ok(agent, "GET", f"/contracts/{cid}/cancellation-quote"))[
        "blocked_reason"
    ] == "CHEQUES_PENDING"
    resp = await _request_cancel(crm, agent, cid)
    assert (resp.status_code, resp.json()["code"]) == (409, "CHEQUES_PENDING")
    await crm.ok(
        finance, "POST", f"/payments/{cheque['id']}/cheque",
        json={"version": cheque["version"], "action": "bounce"},
    )  # fmt: skip

    # Rejected: the contract is signed again.
    cancellation = (await _request_cancel(crm, agent, cid, penalty_pct="20")).json()
    assert (cancellation["total_paid"], cancellation["penalty_pct"]) == ("0.00", "20.00")
    await _err(
        crm, director, "POST", f"/cancellations/{cancellation['id']}/reject", 422,
        json={"version": cancellation["version"]},
    )  # fmt: skip
    cancellation = await crm.ok(
        director, "POST", f"/cancellations/{cancellation['id']}/reject",
        json={"version": cancellation["version"], "notes": "نحاول الاحتفاظ بالعميل"},
    )  # fmt: skip
    assert cancellation["status"] == "rejected"
    assert (await _contract(crm, agent, cid))["status"] == "signed"
    code = await _err(
        crm, director, "POST", f"/cancellations/{cancellation['id']}/approve", 409,
        json={"version": cancellation["version"]},
    )  # fmt: skip
    assert code == "CANCELLATION_NOT_PENDING"

    # Withdrawn by the requester (another agent may not).
    cancellation = (await _request_cancel(crm, agent, cid)).json()
    await _err(
        crm, teams["a2"], "POST", f"/cancellations/{cancellation['id']}/withdraw", 404,
        json={"version": cancellation["version"]},
    )  # fmt: skip
    cancellation = await crm.ok(
        agent, "POST", f"/cancellations/{cancellation['id']}/withdraw",
        json={"version": cancellation["version"], "reason": "العميل تراجع"},
    )  # fmt: skip
    assert cancellation["status"] == "withdrawn"
    life = await _lifecycle(crm, agent, cid)
    assert life["cancellation"] is None
    assert [c["status"] for c in life["past_cancellations"]] == ["withdrawn", "rejected"]

    # A director can't approve their own request; with nothing paid it is refunded at once.
    cancellation = (await _request_cancel(crm, director, cid)).json()
    code = await _err(
        crm, director, "POST", f"/cancellations/{cancellation['id']}/approve", 403,
        json={"version": cancellation["version"]},
    )  # fmt: skip
    assert code == "APPROVAL_OWN_REQUEST"
    cancellation = await crm.ok(
        admin, "POST", f"/cancellations/{cancellation['id']}/approve",
        json={"version": cancellation["version"]},
    )  # fmt: skip
    assert (cancellation["status"], cancellation["refund_amount"]) == ("refunded", "0.00")
    resp = await _request_cancel(crm, agent, cid)
    assert (resp.status_code, resp.json()["code"]) == (409, "CONTRACT_NOT_SIGNED")

    # Reasons are managed like lost reasons; an inactive one can't be picked.
    await _err(crm, agent, "POST", "/cancellation-reasons", 403, json={"name_ar": "سبب"})
    reason = await crm.ok(admin, "POST", "/cancellation-reasons", 201, json={"name_ar": "وفاة"})
    await _err(crm, admin, "POST", "/cancellation-reasons", 409, json={"name_ar": "وفاة"})
    reason = await crm.ok(
        admin, "PATCH", f"/cancellation-reasons/{reason['id']}",
        json={"version": reason["version"], "is_active": False},
    )  # fmt: skip
    assert reason["id"] not in {
        r["id"] for r in await crm.ok(agent, "GET", "/cancellation-reasons")
    }
    other = await _lead(crm, agent, second["project_id"], PHONE_B)
    signed = await _broker_contract(crm, agent, second, other)
    code = await _err(
        crm, agent, "POST", f"/contracts/{signed['id']}/cancellations", 422,
        json={"contract_version": signed["version"], "reason_id": reason["id"]},
    )  # fmt: skip
    assert code == "CANCELLATION_REASON_NOT_FOUND"


async def test_transfer_to_a_new_buyer(
    crm: Api, admin: User, teams: dict[str, Any], finance: User
) -> None:
    agent, director = teams["a1"], teams["director"]
    (unit,) = await priced_units(crm, admin, n=1)
    lead = await _lead(crm, agent, unit["project_id"])
    contract = await _broker_contract(crm, agent, unit, lead)
    cid = contract["id"]
    await _pay(crm, finance, cid, "120000")
    seller = contract["contact_id"]
    buyer = await crm.contact(agent, PHONE_B, full_name_ar="كريم عادل")
    partner = await crm.contact(agent, "01212345678", full_name_ar="سارة عادل")

    quote = await crm.ok(agent, "GET", f"/contracts/{cid}/transfer-quote")
    assert (quote["fee_mode"], quote["transfer_fee"]) == ("pct", "24000.00")  # 2% of net price
    assert quote["remaining_balance"] == "1080000.00"
    assert quote["blocked_reason"] is None

    url = f"/contracts/{cid}/transfers"
    body = {
        "contract_version": contract["version"],
        "parties": [{"contact_id": buyer["id"], "share_pct": "60"},
                    {"contact_id": partner["id"], "share_pct": "40"}],
        "effective_date": TODAY.isoformat(),
    }  # fmt: skip
    same = {**body, "parties": [{"contact_id": seller, "share_pct": "100"}]}
    assert await _err(crm, agent, "POST", url, 422, json=same) == "TRANSFER_SAME_BUYERS"
    bad_shares = {**body, "parties": [{"contact_id": buyer["id"], "share_pct": "60"}]}
    assert await _err(crm, agent, "POST", url, 422, json=bad_shares) == "PARTY_SHARES_INVALID"
    future = {**body, "effective_date": (TODAY + timedelta(days=1)).isoformat()}
    assert await _err(crm, agent, "POST", url, 422, json=future) == "TRANSFER_DATE_INVALID"

    transfer = await crm.ok(agent, "POST", url, 201, json=body)
    assert transfer["status"] == "pending_approval"
    assert transfer["transfer_number"].startswith(f"ESH-T-{TODAY.year}-")
    assert transfer["transfer_fee"] == "24000.00"
    assert [p["name_ar"] for p in transfer["to_parties"]] == ["كريم عادل", "سارة عادل"]
    assert transfer["from_parties"][0]["contact_id"] == seller
    assert await _err(crm, agent, "POST", url, 409, json=body) == "TRANSFER_PENDING"
    resp = await _request_cancel(crm, agent, cid)
    assert (resp.status_code, resp.json()["code"]) == (409, "TRANSFER_PENDING")
    await _err(
        crm, agent, "POST", f"/transfers/{transfer['id']}/approve", 403,
        json={"version": transfer["version"]},
    )  # fmt: skip

    transfer = await crm.ok(
        director, "POST", f"/transfers/{transfer['id']}/approve",
        json={"version": transfer["version"]},
    )  # fmt: skip
    assert transfer["status"] == "completed"
    assert transfer["remaining_balance"] == "1080000.00"
    detail = await _contract(crm, agent, cid)
    assert detail["contact_id"] == buyer["id"]
    current = [p for p in detail["parties"] if p["valid_to"] is None]
    former = [p for p in detail["parties"] if p["valid_to"] is not None]
    assert [(p["contact_id"], p["share_pct"], p["is_primary"]) for p in current] == [
        (buyer["id"], "60.00", True), (partner["id"], "40.00", False),
    ]  # fmt: skip
    assert [(p["contact_id"], p["valid_to"]) for p in former] == [(seller, TODAY.isoformat())]
    occupancy = await crm.ok(agent, "GET", f"/units/{unit['id']}/occupancy")
    assert occupancy["contact_name_ar"] == "كريم عادل"
    assert (await _unit(crm, agent, unit["id"]))["status"] == "contracted"

    # Same plan and installments; the fee is a new charge; history kept on the statement.
    statement = await _statement(crm, finance, cid)
    assert [i["amount"] for i in statement["installments"]] == ["120000.00", "1080000.00"]
    (fee,) = statement["charges"]
    assert (fee["kind"], fee["amount"], fee["status"]) == ("transfer_fee", "24000.00", "open")
    assert [p["name_ar"] for p in statement["parties"]] == ["كريم عادل", "سارة عادل"]
    assert [p["valid_to"] for p in statement["former_parties"]] == [TODAY.isoformat()]
    for lang in ("ar", "en"):  # the PDF lists the former buyers too
        resp = await crm.call(
            finance, "GET", f"/contracts/{cid}/statement.pdf", params={"lang": lang}
        )
        assert (resp.status_code, resp.content[:4]) == (200, b"%PDF")
    (receipt,) = [p for p in statement["payments"] if p["kind"] == "receipt"]
    assert receipt["contact_id"] == seller  # payments keep their payer
    payment = await _pay(crm, finance, cid, "24000")
    assert payment["contact_id"] == buyer["id"]

    # Both buyers' timelines show it; the seller still finds the contract.
    for contact_id in (seller, buyer["id"]):
        page = await crm.ok(agent, "GET", f"/contacts/{contact_id}/timeline")
        notes = [i for i in page["items"] if i["kind"] == "activity"]
        assert any(transfer["transfer_number"] in (n["activity"]["body"] or "") for n in notes)
    sellers = await crm.ok(agent, "GET", "/contracts", params={"contact_id": seller})
    assert [c["id"] for c in sellers["items"]] == [cid]

    # Rejected and withdrawn requests change nothing.
    again = await crm.ok(
        agent, "POST", url, 201,
        json={**body, "contract_version": detail["version"], "transfer_fee": "0",
              "parties": [{"contact_id": seller, "share_pct": "100"}]},
    )  # fmt: skip
    again = await crm.ok(
        director, "POST", f"/transfers/{again['id']}/reject",
        json={"version": again["version"], "notes": "لا"},
    )  # fmt: skip
    assert again["status"] == "rejected"
    detail = await _contract(crm, agent, cid)
    third = await crm.ok(
        agent, "POST", url, 201,
        json={**body, "contract_version": detail["version"],
              "parties": [{"contact_id": seller, "share_pct": "100"}]},
    )  # fmt: skip
    third = await crm.ok(
        agent, "POST", f"/transfers/{third['id']}/withdraw", json={"version": third["version"]}
    )
    assert third["status"] == "withdrawn"
    assert (await _contract(crm, agent, cid))["contact_id"] == buyer["id"]
    listed = await crm.ok(agent, "GET", "/transfers", params={"status": "completed"})
    assert [t["id"] for t in listed["items"]] == [transfer["id"]]


async def test_transfer_blocked_by_arrears(crm: Api, admin: User, teams: dict[str, Any]) -> None:
    agent = teams["a1"]
    (unit,) = await priced_units(crm, admin, n=1)
    lead = await _lead(crm, agent, unit["project_id"])
    late = TODAY - timedelta(days=30)
    lines = [
        {"kind": "down_payment", "due_date": late.isoformat(), "amount": "600000"},
        {"kind": "installment", "due_date": (TODAY + timedelta(days=30)).isoformat(),
         "amount": "600000"},
    ]  # fmt: skip
    contract = await _signed(crm, agent, unit, lead, lines)
    buyer = await crm.contact(agent, PHONE_B)
    quote = await crm.ok(agent, "GET", f"/contracts/{contract['id']}/transfer-quote")
    assert (quote["blocked_reason"], quote["overdue_amount"]) == ("TRANSFER_ARREARS", "600000.00")
    body = {
        "contract_version": contract["version"],
        "parties": [{"contact_id": buyer["id"], "share_pct": "100"}],
        "effective_date": TODAY.isoformat(),
    }
    url = f"/contracts/{contract['id']}/transfers"
    assert await _err(crm, agent, "POST", url, 409, json=body) == "TRANSFER_ARREARS"
    await crm.ok(admin, "PUT", "/settings/transfer_requires_no_arrears", json={"value": False})
    contract = await _contract(crm, agent, contract["id"])
    transfer = await crm.ok(
        agent, "POST", url, 201, json={**body, "contract_version": contract["version"]}
    )
    assert transfer["status"] == "pending_approval"


async def test_handover_delivers_the_unit(
    crm: Api, admin: User, teams: dict[str, Any], finance: User
) -> None:
    agent = teams["a1"]
    (unit,) = await priced_units(crm, admin, n=1)
    lead = await _lead(crm, agent, unit["project_id"])
    contract = await _broker_contract(crm, agent, unit, lead)
    cid = contract["id"]
    url = f"/contracts/{cid}/handover"
    await _err(crm, agent, "POST", url, 403, json={"contract_version": contract["version"]})
    code = await _err(
        crm, finance, "POST", url, 422,
        json={"contract_version": contract["version"],
              "handed_over_on": (TODAY + timedelta(days=1)).isoformat()},
    )  # fmt: skip
    assert code == "VALIDATION_FAILED"

    # Handed over before the last installment: delivered, not sold.
    life = await crm.ok(
        finance, "POST", url,
        json={"contract_version": contract["version"], "notes": "استلم المفاتيح"},
    )  # fmt: skip
    assert life["handed_over_at"] is not None
    assert life["handed_over_by_name"] == "المالية"
    assert life["can_handover"] is False
    assert life["cancellation_blocked_reason"] == "CONTRACT_HANDED_OVER"
    assert (await _unit(crm, agent, unit["id"]))["status"] == "delivered"
    contract = await _contract(crm, agent, cid)
    code = await _err(
        crm, finance, "POST", url, 409, json={"contract_version": contract["version"]}
    )
    assert code == "CONTRACT_HANDED_OVER"
    resp = await _request_cancel(crm, agent, cid)
    assert (resp.status_code, resp.json()["code"]) == (409, "CONTRACT_HANDED_OVER")

    # Paying in full sets fully_paid_at but the unit stays delivered.
    await _pay(crm, finance, cid, "1200000")
    contract = await _contract(crm, agent, cid)
    assert contract["fully_paid_at"] is not None
    assert contract["handed_over_at"] is not None
    assert (await _unit(crm, agent, unit["id"]))["status"] == "delivered"
