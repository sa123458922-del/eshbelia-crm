"""Broker companies and agents, broker users, lead protection, the portal, commission rules
and commissions (Phase 7)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import cairo_today
from app.core.permissions import Role
from app.modules.audit.models import AuditLog
from app.modules.users.models import User
from tests.conftest import UserFactory
from tests.integration.conftest import PHONE_A, PHONE_B, Api, route_to
from tests.integration.test_finance import _pay
from tests.integration.test_pipeline_activities import _reason
from tests.integration.test_sales import _err, _lead, priced_units

pytestmark = pytest.mark.integration

D = Decimal
TODAY = cairo_today()
PHONE_C = "01212345678"
PHONE_D = "01512345678"


@pytest.fixture
async def finance(make_user: UserFactory) -> User:
    return await make_user(Role.FINANCE, full_name_ar="المالية")


async def _company(crm: Api, user: User, name: str = "النخبة للتسويق", **kw: Any) -> Any:
    return await crm.ok(user, "POST", "/broker-companies", 201, json={"name_ar": name, **kw})


async def _agent(crm: Api, user: User, company: Any, phone: str, name: str = "سامي") -> Any:
    return await crm.ok(
        user, "POST", f"/broker-companies/{company['id']}/agents", 201,
        json={"full_name_ar": name, "phone": phone},
    )  # fmt: skip


async def _broker_user(make_user: UserFactory, agent: Any) -> User:
    return await make_user(Role.BROKER, broker_agent_id=agent["id"])


async def _register(crm: Api, broker: User, phone: str, expect: int = 201, **kw: Any) -> Any:
    body = {"name": "عميل الوسيط", "phone": phone, **kw}
    return await crm.ok(broker, "POST", "/portal/leads", expect, json=body)


async def test_companies_and_agents(crm: Api, admin: User, teams: dict[str, Any]) -> None:
    agent, director = teams["a1"], teams["director"]
    body = {"name_ar": "النخبة للتسويق", "commercial_register_no": "CR-1001"}
    await _err(crm, agent, "POST", "/broker-companies", 403, json=body)
    company = await crm.ok(director, "POST", "/broker-companies", 201, json=body)
    assert company["status"] == "active"
    assert company["stats"]["agents"] == 0
    code = await _err(
        crm, director, "POST", "/broker-companies", 409, json={"name_ar": "النخبة للتسويق"}
    )
    assert code == "BROKER_NAME_TAKEN"
    code = await _err(
        crm, director, "POST", "/broker-companies", 409,
        json={"name_ar": "شركة أخرى", "commercial_register_no": "CR-1001"},
    )  # fmt: skip
    assert code == "BROKER_REGISTER_TAKEN"
    bad_dates = {"name_ar": "شركة", "agreement_start": "2027-01-01", "agreement_end": "2026-01-01"}
    await _err(crm, director, "POST", "/broker-companies", 422, json=bad_dates)

    sami = await _agent(crm, director, company, PHONE_C)
    assert sami["phone_e164"] == "+201212345678"
    assert sami["login"] is None
    # The same number typed differently is the same phone.
    code = await _err(
        crm, director, "POST", f"/broker-companies/{company['id']}/agents", 409,
        json={"full_name_ar": "آخر", "phone": "+20 121 234 5678"},
    )  # fmt: skip
    assert code == "BROKER_PHONE_TAKEN"
    spare = await _agent(crm, director, company, PHONE_D, name="مؤقت")

    # Agents (brokers:read) can look companies up, by an agent's phone too.
    found = await crm.ok(agent, "GET", "/broker-companies", params={"q": "121234"})
    assert [c["id"] for c in found["items"]] == [company["id"]]
    detail = await crm.ok(agent, "GET", f"/broker-companies/{company['id']}")
    assert {a["id"] for a in detail["agents"]} == {sami["id"], spare["id"]}
    assert detail["stats"]["agents"] == 2

    await crm.ok(
        director, "DELETE", f"/broker-agents/{spare['id']}", 204,
        params={"version": spare["version"]},
    )  # fmt: skip
    sami = await crm.ok(
        director, "PATCH", f"/broker-agents/{sami['id']}",
        json={"version": sami["version"], "full_name_en": "Sami"},
    )  # fmt: skip
    assert sami["full_name_en"] == "Sami"

    other = await _company(crm, director, "الأفق العقارية")
    suspended = await crm.ok(
        director, "PATCH", f"/broker-companies/{other['id']}",
        json={"version": other["version"], "status": "suspended"},
    )  # fmt: skip
    assert suspended["status"] == "suspended"
    options = await crm.ok(agent, "GET", "/broker-companies/options")
    assert [o["id"] for o in options] == [company["id"]]
    assert [a["id"] for a in options[0]["agents"]] == [sami["id"]]
    listed = await crm.ok(agent, "GET", "/broker-companies", params={"status": "suspended"})
    assert [c["id"] for c in listed["items"]] == [other["id"]]

    # A company nobody uses can go; one with clients can only be suspended.
    await crm.ok(
        director, "DELETE", f"/broker-companies/{other['id']}", 204,
        params={"version": suspended["version"]},
    )  # fmt: skip
    project = await crm.ok(
        admin, "POST", "/projects", 201,
        json={"code": "SD9", "name_ar": "مشروع", "city": "مدينة السادات"},
    )  # fmt: skip
    await crm.lead(
        agent, source="broker", broker_company_id=company["id"],
        interest_project_id=project["id"],
    )  # fmt: skip
    company = await crm.ok(agent, "GET", f"/broker-companies/{company['id']}")
    assert company["stats"]["leads"] == 1
    code = await _err(
        crm, director, "DELETE", f"/broker-companies/{company['id']}", 409,
        params={"version": company["version"]},
    )  # fmt: skip
    assert code == "IN_USE"


async def test_broker_users_are_linked_to_one_agent(
    crm: Api, admin: User, teams: dict[str, Any]
) -> None:
    company = await _company(crm, admin)
    sami = await _agent(crm, admin, company, PHONE_C)
    base = {
        "email": "sami@broker.example",
        "full_name_ar": "سامي",
        "role": "broker",
        "password": "Temp-Pass-2026",
    }
    code = await _err(crm, admin, "POST", "/users", 422, json=base)
    assert code == "BROKER_AGENT_REQUIRED"
    await _err(
        crm, admin, "POST", "/users", 422,
        json={**base, "broker_agent_id": sami["id"], "team_id": str(teams["t1"].id)},
    )  # fmt: skip
    user = await crm.ok(admin, "POST", "/users", 201, json={**base, "broker_agent_id": sami["id"]})
    assert user["broker_agent_id"] == sami["id"]
    code = await _err(
        crm, admin, "POST", "/users", 409,
        json={**base, "email": "other@broker.example", "broker_agent_id": sami["id"]},
    )  # fmt: skip
    assert code == "BROKER_AGENT_HAS_LOGIN"
    await _err(
        crm, admin, "POST", "/users", 422,
        json={**base, "email": "x@eshbelia.example", "role": "sales_agent",
              "broker_agent_id": sami["id"]},
    )  # fmt: skip
    detail = await crm.ok(admin, "GET", f"/broker-companies/{company['id']}")
    assert detail["agents"][0]["login"]["email"] == "sami@broker.example"
    # Moving the user out of the broker role drops the link.
    changed = await crm.ok(
        admin, "PATCH", f"/users/{user['id']}",
        json={"version": user["version"], "role": "viewer"},
    )  # fmt: skip
    assert changed["broker_agent_id"] is None


async def test_staff_credit_brokers_on_leads(crm: Api, admin: User, teams: dict[str, Any]) -> None:
    agent = teams["a1"]
    company = await _company(crm, admin)
    sami = await _agent(crm, admin, company, PHONE_C)
    other = await _company(crm, admin, "الأفق العقارية")
    stranger = await _agent(crm, admin, other, PHONE_D, name="غريب")

    code = await _err(
        crm, agent, "POST", "/leads", 422,
        json={"source": "walk_in", "broker_company_id": company["id"],
              "contact": {"full_name_ar": "عميل", "phones": [{"phone": PHONE_A}]}},
    )  # fmt: skip
    assert code == "BROKER_SOURCE_REQUIRED"
    code = await _err(
        crm, agent, "POST", "/leads", 422,
        json={"source": "broker", "broker_company_id": company["id"],
              "broker_agent_id": stranger["id"],
              "contact": {"full_name_ar": "عميل", "phones": [{"phone": PHONE_A}]}},
    )  # fmt: skip
    assert code == "BROKER_AGENT_NOT_FOUND"

    lead = await crm.lead(
        agent, source="broker", broker_company_id=company["id"], broker_agent_id=sami["id"]
    )
    detail = await crm.ok(agent, "GET", f"/leads/{lead['id']}")
    assert detail["broker_company"]["name_ar"] == "النخبة للتسويق"
    assert detail["broker_agent"]["id"] == sami["id"]
    registered = detail["broker_registered_at"]
    assert detail["broker_protected_until"] is not None
    listed = await crm.ok(agent, "GET", "/leads", params={"broker_company_id": company["id"]})
    assert [r["id"] for r in listed["items"]] == [lead["id"]]
    assert listed["items"][0]["broker_company_name_ar"] == "النخبة للتسويق"

    await crm.ok(
        admin, "PATCH", f"/broker-companies/{other['id']}",
        json={"version": other["version"], "status": "suspended"},
    )  # fmt: skip
    code = await _err(
        crm, agent, "PATCH", f"/leads/{lead['id']}", 422,
        json={"version": detail["version"], "broker_company_id": other["id"]},
    )  # fmt: skip
    assert code == "BROKER_SUSPENDED"
    # Changing the agent keeps the registration time; a new company restarts it.
    moved = await crm.ok(
        agent, "PATCH", f"/leads/{lead['id']}",
        json={"version": detail["version"], "broker_agent_id": None},
    )  # fmt: skip
    assert moved["broker_agent_id"] is None
    assert moved["broker_registered_at"] == registered

    walk_in = await crm.lead(agent, contact={"full_name_ar": "آخر", "phones": [{"phone": PHONE_B}]})
    code = await _err(
        crm, agent, "PATCH", f"/leads/{walk_in['id']}", 422,
        json={"version": walk_in["version"], "broker_company_id": company["id"]},
    )  # fmt: skip
    assert code == "BROKER_SOURCE_REQUIRED"


async def test_portal_registration_and_protection(
    crm: Api,
    admin: User,
    teams: dict[str, Any],
    make_user: UserFactory,
    db_session: AsyncSession,
) -> None:
    await route_to(crm, admin, teams["t1"])
    (unit,) = await priced_units(crm, admin, n=1)
    project_id = unit["project_id"]
    nile = await _company(crm, admin, "النيل للوساطة")
    nile_broker = await _broker_user(make_user, await _agent(crm, admin, nile, PHONE_C))
    delta = await _company(crm, admin, "الدلتا للوساطة")
    delta_broker = await _broker_user(make_user, await _agent(crm, admin, delta, PHONE_D))

    me = await crm.ok(nile_broker, "GET", "/portal/me")
    assert me["company"]["name_ar"] == "النيل للوساطة"
    assert me["protection_days"] == 90
    # Staff aren't broker agents, even an admin; brokers can't use staff endpoints.
    await _err(crm, admin, "GET", "/portal/me", 403)
    await _err(crm, nile_broker, "GET", "/leads", 403)

    projects = await crm.ok(nile_broker, "GET", "/portal/projects")
    mine = next(p for p in projects if p["id"] == project_id)
    assert mine["available_units"] == 1
    assert mine["price_from"] == "1200000.00"
    units = await crm.ok(nile_broker, "GET", f"/portal/projects/{project_id}/units")
    assert [u["code"] for u in units] == [unit["code"]]

    # A new client: a broker lead, routed like any other.
    phone_x = "01001112222"
    created = await _register(crm, nile_broker, phone_x, project_id=project_id, notes="يريد 3 غرف")
    assert created["status"] == "registered"
    lead = await crm.ok(admin, "GET", f"/leads/{created['reference']}")
    assert lead["source"] == "broker"
    assert lead["broker_company_id"] == nile["id"]
    assert lead["team_id"] == str(teams["t1"].id)
    assert lead["assigned_to_id"] is not None
    page = await crm.ok(nile_broker, "GET", "/portal/leads")
    assert [r["id"] for r in page["items"]] == [created["reference"]]
    assert page["items"][0]["client_name_ar"] == "عميل الوسيط"
    assert page["items"][0]["sales_agent_name"] is not None

    # Already registered: the same answer whoever holds the client, and nothing more.
    for broker in (nile_broker, delta_broker):
        resp = await crm.call(
            broker, "POST", "/portal/leads",
            json={"name": "عميل س", "phone": "+20 100 111 2222", "project_id": project_id},
        )  # fmt: skip
        assert resp.status_code == 409
        body = resp.json()
        assert body["code"] == "CLIENT_ALREADY_REGISTERED"
        assert not {"lead_id", "owner_name", "company", "contact"} & set(body)
    # Eshbelia's own open client is protected too.
    await crm.lead(
        teams["a1"], contact={"full_name_ar": "عميل مباشر", "phones": [{"phone": PHONE_A}]}
    )
    resp = await crm.call(
        nile_broker, "POST", "/portal/leads", json={"name": "عميل ص", "phone": PHONE_A}
    )
    assert resp.json()["code"] == "CLIENT_ALREADY_REGISTERED"

    # A known contact with nothing open gets a new broker lead, without revealing it.
    old = await crm.lead(
        teams["a1"], contact={"full_name_ar": "الاسم المسجل عندنا", "phones": [{"phone": PHONE_B}]}
    )
    await crm.ok(
        teams["a1"], "PATCH", f"/leads/{old['id']}/stage",
        json={"version": old["version"], "stage": "lost",
              "lost_reason_id": await _reason(crm, teams["a1"])},
    )  # fmt: skip
    again = await _register(crm, delta_broker, PHONE_B)
    assert again["status"] == "registered"
    attached = await crm.ok(admin, "GET", f"/leads/{again['reference']}")
    assert attached["contact_id"] == old["contact_id"]
    shown = await crm.ok(delta_broker, "GET", f"/portal/leads/{again['reference']}")
    assert shown["client_name_ar"] == "عميل الوسيط"  # what the broker typed, not our record
    assert shown["phone_e164"] == "+201112345678"
    await _err(crm, nile_broker, "GET", f"/portal/leads/{again['reference']}", 404)

    # Protection ran out: another broker's registration takes the client over.
    await db_session.execute(
        text("UPDATE leads SET broker_registered_at = now() - interval '91 days' WHERE id = :id"),
        {"id": created["reference"]},
    )
    await db_session.commit()
    taken = await _register(crm, delta_broker, phone_x, project_id=project_id)
    assert taken == {**taken, "status": "taken_over", "reference": created["reference"]}
    lead = await crm.ok(admin, "GET", f"/leads/{created['reference']}")
    assert lead["broker_company_id"] == delta["id"]
    assert lead["inquiry_count"] == 2
    assert (await crm.ok(nile_broker, "GET", "/portal/leads"))["total"] == 0
    audit = await db_session.scalar(
        select(AuditLog).where(
            AuditLog.entity_type == "leads",
            AuditLog.reason == "broker_protection_ended",
        )
    )
    assert audit is not None
    # Inside the new window nobody else can take it back.
    resp = await crm.call(
        nile_broker, "POST", "/portal/leads",
        json={"name": "عميل ع", "phone": phone_x, "project_id": project_id},
    )  # fmt: skip
    assert resp.json()["code"] == "CLIENT_ALREADY_REGISTERED"

    # A suspended company can still look but can't register; an inactive agent can't log in.
    company = await crm.ok(admin, "GET", f"/broker-companies/{nile['id']}")
    await crm.ok(
        admin, "PATCH", f"/broker-companies/{nile['id']}",
        json={"version": company["version"], "status": "suspended"},
    )  # fmt: skip
    code = await _err(
        crm,
        nile_broker,
        "POST",
        "/portal/leads",
        403,
        json={"name": "عميل و", "phone": "01009998888"},
    )
    assert code == "BROKER_SUSPENDED"
    await crm.ok(nile_broker, "GET", "/portal/leads")
    agent = (await crm.ok(admin, "GET", f"/broker-companies/{nile['id']}"))["agents"][0]
    await crm.ok(
        admin, "PATCH", f"/broker-agents/{agent['id']}",
        json={"version": agent["version"], "is_active": False},
    )  # fmt: skip
    assert await _err(crm, nile_broker, "GET", "/portal/me", 403) == "BROKER_AGENT_INACTIVE"


async def test_commission_rules(crm: Api, admin: User, teams: dict[str, Any]) -> None:
    (unit,) = await priced_units(crm, admin, n=1)
    company = await _company(crm, admin)
    body = {"project_id": unit["project_id"], "rate_pct": "2.5", "effective_from": "2026-01-01"}
    await _err(crm, teams["a1"], "POST", "/commission-rules", 403, json=body)
    default = await crm.ok(admin, "POST", "/commission-rules", 201, json=body)
    assert default["in_effect"] is True
    assert default["company_name_ar"] is None
    code = await _err(
        crm, admin, "POST", "/commission-rules", 409,
        json={**body, "effective_from": "2026-06-01", "rate_pct": "3"},
    )  # fmt: skip
    assert code == "COMMISSION_RULE_OVERLAP"
    # Closing the first one lets the next start after it.
    default = await crm.ok(
        admin, "PATCH", f"/commission-rules/{default['id']}",
        json={"version": default["version"], "effective_to": "2026-05-31"},
    )  # fmt: skip
    later = await crm.ok(
        admin, "POST", "/commission-rules", 201,
        json={**body, "effective_from": "2026-06-01", "rate_pct": "3"},
    )  # fmt: skip
    specific = await crm.ok(
        admin, "POST", "/commission-rules", 201,
        json={**body, "broker_company_id": company["id"], "rate_pct": "4"},
    )  # fmt: skip
    assert specific["company_name_ar"] == "النخبة للتسويق"
    await _err(
        crm, admin, "POST", "/commission-rules", 422,
        json={**body, "effective_from": "2026-06-01", "effective_to": "2026-01-01"},
    )  # fmt: skip
    current = await crm.ok(teams["a1"], "GET", "/commission-rules", params={"in_effect": True})
    assert {r["id"] for r in current["items"]} == {later["id"], specific["id"]}
    await crm.ok(
        admin, "DELETE", f"/commission-rules/{specific['id']}", 204,
        params={"version": specific["version"]},
    )  # fmt: skip
    await _err(crm, admin, "GET", f"/commission-rules/{specific['id']}", 404)


async def _broker_contract(
    crm: Api, agent: User, unit: Any, lead: Any, *, down: str = "120000"
) -> Any:
    """A signed direct contract for 1 200 000: ``down`` today, the rest in a year."""
    contract = await crm.ok(
        agent, "POST", "/contracts", 201, json={"lead_id": lead["id"], "unit_id": unit["id"]}
    )
    rest = D(contract["net_price"]) - D(down)
    await crm.ok(
        agent, "PUT", f"/contracts/{contract['id']}/payment-plan",
        json={"version": contract["version"], "start_date": TODAY.isoformat(), "lines": [
            {"kind": "down_payment", "due_date": TODAY.isoformat(), "amount": down},
            {"kind": "installment", "due_date": (TODAY + timedelta(days=365)).isoformat(),
             "amount": str(rest)},
        ]},
    )  # fmt: skip
    contract = await crm.ok(agent, "GET", f"/contracts/{contract['id']}")
    return await crm.ok(
        agent, "POST", f"/contracts/{contract['id']}/sign", json={"version": contract["version"]}
    )


async def test_commission_lifecycle(
    crm: Api,
    admin: User,
    teams: dict[str, Any],
    finance: User,
    make_user: UserFactory,
) -> None:
    agent = teams["a1"]
    first, second, third = await priced_units(crm, admin, n=3)
    project_id = first["project_id"]
    company = await _company(crm, admin)
    sami = await _agent(crm, admin, company, PHONE_C)
    broker = await _broker_user(make_user, sami)
    await crm.ok(
        admin, "POST", "/commission-rules", 201,
        json={"project_id": project_id, "rate_pct": "2", "effective_from": "2026-01-01"},
    )  # fmt: skip
    await crm.ok(
        admin, "POST", "/commission-rules", 201,
        json={"project_id": project_id, "broker_company_id": company["id"], "rate_pct": "3",
              "eligible_after_collected_pct": "10", "effective_from": "2026-01-01"},
    )  # fmt: skip

    lead = await crm.lead(
        agent, source="broker", broker_company_id=company["id"], broker_agent_id=sami["id"],
        interest_project_id=project_id,
    )  # fmt: skip
    contract = await _broker_contract(crm, agent, first, lead)
    commission = await crm.ok(agent, "GET", f"/contracts/{contract['id']}/commission")
    assert commission["rate_pct"] == "3.0000"  # the company's rule beats the project default
    assert commission["amount"] == "36000.00"
    assert commission["status"] == "pending"
    assert commission["agent_name_ar"] == "سامي"
    lead_now = await crm.ok(agent, "GET", f"/leads/{lead['id']}")
    code = await _err(
        crm, agent, "PATCH", f"/leads/{lead['id']}", 409,
        json={"version": lead_now["version"], "broker_agent_id": None},
    )  # fmt: skip
    assert code == "BROKER_LOCKED"

    # Eligible once 10% of the price is paid; a reversal takes it back.
    await _pay(crm, finance, contract["id"], "100000")
    assert (await crm.ok(agent, "GET", f"/commissions/{commission['id']}"))["status"] == "pending"
    payment = await _pay(crm, finance, contract["id"], "20000")
    commission = await crm.ok(agent, "GET", f"/commissions/{commission['id']}")
    assert commission["status"] == "eligible"
    assert commission["collected_pct"] == "10.0000"
    await crm.ok(
        finance, "POST", f"/payments/{payment['id']}/reverse",
        json={"version": payment["version"], "reason": "مبلغ خاطئ"},
    )  # fmt: skip
    commission = await crm.ok(agent, "GET", f"/commissions/{commission['id']}")
    assert commission["status"] == "pending"
    await _pay(crm, finance, contract["id"], "20000")
    commission = await crm.ok(agent, "GET", f"/commissions/{commission['id']}")
    assert commission["status"] == "eligible"

    # Finance approves, then records the payout.
    v = commission["version"]
    url = f"/commissions/{commission['id']}"
    await _err(crm, agent, "POST", f"{url}/approve", 403, json={"version": v})
    approved = await crm.ok(finance, "POST", f"{url}/approve", json={"version": v})
    assert approved["status"] == "approved"
    assert approved["approved_by_name"] == "المالية"
    future = (TODAY + timedelta(days=2)).isoformat()
    await _err(
        crm, finance, "POST", f"{url}/pay", 422,
        json={"version": approved["version"], "paid_on": future, "payment_reference": "TRX-1"},
    )  # fmt: skip
    paid = await crm.ok(
        finance, "POST", f"{url}/pay",
        json={"version": approved["version"], "paid_on": TODAY.isoformat(),
              "payment_reference": "TRX-1"},
    )  # fmt: skip
    assert paid["status"] == "paid"
    code = await _err(
        crm, finance, "POST", f"{url}/cancel", 409,
        json={"version": paid["version"], "reason": "لا ينطبق"},
    )  # fmt: skip
    assert code == "COMMISSION_STATUS_INVALID"

    # The broker sees it in the portal, with the client's name as they gave it.
    mine = await crm.ok(broker, "GET", "/portal/commissions")
    assert [(c["contract_number"], c["status"]) for c in mine["items"]] == [
        (contract["contract_number"], "paid")
    ]
    detail = await crm.ok(broker, "GET", f"/portal/leads/{lead['id']}")
    assert detail["contract"]["contract_number"] == contract["contract_number"]
    assert detail["commission"]["amount"] == "36000.00"
    me = await crm.ok(broker, "GET", "/portal/me")
    assert me["commissions_paid"] == "36000.00"

    # Another company, with no rule of its own: the project default applies.
    other = await _company(crm, admin, "الأفق العقارية")
    lead2 = await crm.lead(
        agent, source="broker", broker_company_id=other["id"], interest_project_id=project_id,
        contact={"full_name_ar": "عميل آخر", "phones": [{"phone": PHONE_B}]},
    )  # fmt: skip
    contract2 = await _broker_contract(crm, agent, second, lead2)
    c2 = await crm.ok(agent, "GET", f"/contracts/{contract2['id']}/commission")
    assert (c2["rate_pct"], c2["amount"], c2["status"]) == ("2.0000", "24000.00", "eligible")

    # A rate set by hand, then a cancellation; both need a reason.
    adjusted = await crm.ok(
        finance, "POST", f"/commissions/{c2['id']}/adjust",
        json={"version": c2["version"], "rate_pct": "2.5", "basis": "list_price",
              "reason": "اتفاق خاص مع الشركة"},
    )  # fmt: skip
    assert adjusted["amount"] == "30000.00"
    cancelled = await crm.ok(
        finance, "POST", f"/commissions/{c2['id']}/cancel",
        json={"version": adjusted["version"], "reason": "العميل جاء مباشرة"},
    )  # fmt: skip
    assert cancelled["status"] == "cancelled"
    code = await _err(
        crm, finance, "POST", f"/commissions/{c2['id']}/adjust", 409,
        json={"version": cancelled["version"], "rate_pct": "1", "reason": "تجربة أخرى"},
    )  # fmt: skip
    assert code == "COMMISSION_STATUS_INVALID"

    # A lead without a broker earns no commission.
    lead3 = await _lead(crm, agent, project_id, phone="01098765432")
    contract3 = await _broker_contract(crm, agent, third, lead3)
    assert await crm.ok(agent, "GET", f"/contracts/{contract3['id']}/commission") is None

    summary = await crm.ok(finance, "GET", "/commissions/summary")
    by_status = {s["status"]: s for s in summary}
    assert by_status["paid"]["amount"] == "36000.00"
    assert by_status["cancelled"]["count"] == 1
    page = await crm.ok(finance, "GET", "/commissions", params={"status": ["paid", "cancelled"]})
    assert page["total"] == 2
    # Agents see the commissions of their own clients only.
    assert (await crm.ok(teams["b1"], "GET", "/commissions"))["total"] == 0


async def test_no_rule_means_zero_until_finance_sets_it(
    crm: Api, admin: User, teams: dict[str, Any], finance: User
) -> None:
    agent = teams["a1"]
    (unit,) = await priced_units(crm, admin, n=1)
    company = await _company(crm, admin)
    lead = await crm.lead(
        agent, source="broker", broker_company_id=company["id"],
        interest_project_id=unit["project_id"],
    )  # fmt: skip
    contract = await _broker_contract(crm, agent, unit, lead)
    commission = await crm.ok(agent, "GET", f"/contracts/{contract['id']}/commission")
    assert (commission["rate_pct"], commission["amount"]) == ("0.0000", "0.00")
    assert commission["commission_rule_id"] is None
    adjusted = await crm.ok(
        finance, "POST", f"/commissions/{commission['id']}/adjust",
        json={"version": commission["version"], "rate_pct": "1.5", "reason": "النسبة المتفق عليها"},
    )  # fmt: skip
    assert adjusted["amount"] == "18000.00"
