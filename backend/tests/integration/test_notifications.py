"""Phase 9: who is told about what, the bell, preferences, the email outbox and the
reminder jobs."""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import cairo_today
from app.core.config import get_settings
from app.core.permissions import Role
from app.modules.notifications.catalog import FSI, PDI
from app.modules.notifications.delivery import MAX_EMAIL_ATTEMPTS, MemoryMailer, send_pending_emails
from app.modules.notifications.models import EmailStatus, Notification, NotificationPreference
from app.modules.notifications.reminders import (
    send_deadline_reminders,
    send_installment_reminders,
)
from app.modules.users.models import User
from tests.conftest import UserFactory
from tests.integration.conftest import PHONE_B, Api
from tests.integration.test_brokers import (
    PHONE_C,
    _agent,
    _broker_contract,
    _broker_user,
    _company,
)
from tests.integration.test_finance import _pay
from tests.integration.test_pipeline_activities import _move
from tests.integration.test_sales import _err, _lead, _reserve, priced_units, with_plan

pytestmark = pytest.mark.integration

TODAY = cairo_today()


@pytest.fixture
async def finance(make_user: UserFactory) -> User:
    return await make_user(Role.FINANCE, full_name_ar="المالية")


def plain(text: str) -> str:
    """The text without its direction isolates."""
    return text.replace(FSI, "").replace(PDI, "")


async def _told(session: AsyncSession, kind: str) -> Counter[uuid.UUID]:
    """How many notices of ``kind`` each user got."""
    rows = await session.scalars(select(Notification.user_id).where(Notification.kind == kind))
    return Counter(rows.all())


async def _assign(crm: Api, by: User, lead: Any, to: User) -> Any:
    lead = await crm.ok(by, "GET", f"/leads/{lead['id']}")
    return await crm.ok(
        by, "POST", f"/leads/{lead['id']}/assign",
        json={"version": lead["version"], "assigned_to_id": str(to.id)},
    )  # fmt: skip


async def test_stage_change_tells_the_owner(
    crm: Api, teams: dict[str, Any], db_session: AsyncSession
) -> None:
    agent, manager = teams["a1"], teams["m1"]
    lead = await crm.lead(
        agent, contact={"full_name_ar": "سارة علي", "full_name_en": "Sara Ali",
                        "phones": [{"phone": PHONE_B}]},
    )  # fmt: skip
    # Moving your own lead tells no one.
    lead = await _move(crm, agent, lead, "contacted")
    assert await _told(db_session, "lead.stage_changed") == Counter()
    # The manager moving it tells the agent, in the agent's language, with both stages.
    await _move(crm, manager, lead, "qualified")
    assert await _told(db_session, "lead.stage_changed") == Counter({agent.id: 1})
    (item,) = (await crm.ok(agent, "GET", "/notifications"))["items"]
    assert (item["kind"], item["category"]) == ("lead.stage_changed", "pipeline")
    assert plain(item["body"]) == "نقل مدير 1 العميل سارة علي من «تم التواصل» إلى «مؤهَّل»."
    assert item["link"] == f"/leads/{lead['id']}"
    english = await crm.ok(agent, "GET", "/notifications", params={"lang": "en"})
    assert plain(english["items"][0]["body"]).endswith(
        "moved Sara Ali from “Contacted” to “Qualified”."
    )


# ---------------- the bell ----------------


async def test_bell_read_and_unread(crm: Api, admin: User, teams: dict[str, Any]) -> None:
    agent, other = teams["a1"], teams["a2"]
    mine = await crm.lead(
        agent, contact={"full_name_ar": "محمد أحمد", "full_name_en": "Mohamed Ahmed",
                        "phones": [{"phone": PHONE_B}]},
    )  # fmt: skip
    # Your own lead tells you nothing; one an admin hands you does.
    assert (await crm.ok(agent, "GET", "/notifications/summary"))["unread"] == 0
    await _assign(crm, admin, mine, other)
    await _assign(crm, admin, mine, agent)

    page = await crm.ok(agent, "GET", "/notifications")
    assert page["total"] == 1
    (item,) = page["items"]
    assert item["kind"] == "lead.assigned"
    assert item["category"] == "leads"
    assert item["title"] == "عميل جديد مُسند إليك"  # the user's own language: Arabic
    assert plain(item["body"]) == "تم إسناد العميل محمد أحمد إليك."
    assert item["link"] == f"/leads/{mine['id']}"
    assert item["read_at"] is None
    english = await crm.ok(agent, "GET", "/notifications", params={"lang": "en"})
    assert plain(english["items"][0]["body"]) == "Mohamed Ahmed has been assigned to you."
    assert (await crm.ok(agent, "GET", "/notifications/summary"))["unread"] == 1

    # Only its owner may touch it.
    url = f"/notifications/{item['id']}"
    assert await _err(crm, other, "POST", f"{url}/read", 404) == "NOTIFICATION_NOT_FOUND"
    read = await crm.ok(agent, "POST", f"{url}/read")
    assert read["read_at"] is not None
    again = await crm.ok(agent, "POST", f"{url}/read")
    assert again["read_at"] == read["read_at"]  # reading twice keeps the first time
    assert (await crm.ok(agent, "GET", "/notifications/summary"))["unread"] == 0
    assert (await crm.ok(agent, "GET", "/notifications", params={"unread_only": True}))[
        "total"
    ] == 0
    assert (await crm.ok(agent, "POST", f"{url}/unread"))["read_at"] is None

    # Read all, optionally one category at a time.
    assert (await crm.ok(agent, "POST", "/notifications/read-all", params={"category": "sales"}))[
        "marked"
    ] == 0
    assert (await crm.ok(agent, "POST", "/notifications/read-all"))["marked"] == 1
    assert (await crm.ok(agent, "GET", "/notifications/summary"))["unread"] == 0
    filtered = await crm.ok(agent, "GET", "/notifications", params={"category": "finance"})
    assert filtered["total"] == 0


async def test_preferences(
    crm: Api, admin: User, teams: dict[str, Any], db_session: AsyncSession
) -> None:
    agent = teams["a1"]
    prefs = await crm.ok(agent, "GET", "/notifications/preferences")
    kinds = {p["kind"]: p for p in prefs}
    assert kinds["lead.assigned"] == {
        "kind": "lead.assigned", "category": "leads", "label": "إسناد عميل إليّ",
        "in_app": True, "email": True, "default_email": True,
    }  # fmt: skip
    # Only what an agent can receive: no approvals, no broker kinds.
    assert "cancellation.requested" not in kinds
    assert "commission.paid" not in kinds
    assert "discount.requested" not in kinds
    director = {
        p["kind"] for p in await crm.ok(teams["director"], "GET", "/notifications/preferences")
    }
    assert {"cancellation.requested", "transfer.requested", "discount.requested"} <= director
    english = await crm.ok(agent, "GET", "/notifications/preferences", params={"lang": "en"})
    assert english[0]["label"] == "A lead is assigned to me"

    code = await _err(
        crm, agent, "PUT", "/notifications/preferences", 422,
        json={"items": [{"kind": "cancellation.requested", "in_app": True, "email": False}]},
    )  # fmt: skip
    assert code == "NOTIFICATION_KIND_UNAVAILABLE"

    # Off everywhere: nothing is stored for that kind any more.
    await crm.ok(
        agent, "PUT", "/notifications/preferences",
        json={"items": [{"kind": "lead.assigned", "in_app": False, "email": False},
                        {"kind": "lead.reinquiry", "in_app": True, "email": True}]},
    )  # fmt: skip
    lead = await crm.lead(
        teams["a2"], contact={"full_name_ar": "سعيد", "phones": [{"phone": PHONE_B}]}
    )
    await _assign(crm, admin, lead, agent)
    assert (await _told(db_session, "lead.assigned"))[agent.id] == 0

    # Email only: stored for the outbox, not shown in the bell.
    out = await crm.ok(
        agent, "PUT", "/notifications/preferences",
        json={"items": [{"kind": "lead.assigned", "in_app": False, "email": True}]},
    )  # fmt: skip
    assert next(p for p in out if p["kind"] == "lead.assigned")["in_app"] is False
    await _assign(crm, admin, lead, teams["a2"])
    await _assign(crm, admin, lead, agent)
    row = await db_session.scalar(
        select(Notification).where(
            Notification.user_id == agent.id, Notification.kind == "lead.assigned"
        )
    )
    assert row is not None
    assert (row.in_app, row.email_status) == (False, EmailStatus.PENDING)
    assert (await crm.ok(agent, "GET", "/notifications"))["total"] == 0

    # Back to the default: the stored choice goes away.
    await crm.ok(
        agent, "PUT", "/notifications/preferences",
        json={"items": [{"kind": "lead.assigned", "in_app": True, "email": True}]},
    )  # fmt: skip
    stored = await db_session.scalars(
        select(NotificationPreference.kind).where(NotificationPreference.user_id == agent.id)
    )
    assert stored.all() == ["lead.reinquiry"]


# ---------------- email ----------------


async def test_email_outbox(
    crm: Api, admin: User, teams: dict[str, Any], db_session: AsyncSession
) -> None:
    agent = teams["a1"]
    await db_session.execute(update(User).where(User.id == teams["a2"].id).values(locale="en"))
    await db_session.commit()
    lead = await crm.lead(
        agent, contact={"full_name_ar": "محمد أحمد", "full_name_en": "Mohamed Ahmed",
                        "phones": [{"phone": PHONE_B}]},
    )  # fmt: skip
    await _assign(crm, admin, lead, teams["a2"])
    await _assign(crm, admin, lead, agent)
    now = datetime.now(UTC)

    mailer = MemoryMailer()
    assert await send_pending_emails(db_session, mailer, now) == 2
    by_to = {e.to: e for e in mailer.sent}
    arabic, english = by_to[agent.email], by_to[teams["a2"].email]
    base = get_settings().web_base_url
    assert arabic.subject == "عميل جديد مُسند إليك | Eshbelia"
    assert f"{base}/ar/leads/{lead['id']}" in arabic.text
    assert 'dir="rtl"' in arabic.html
    assert english.subject == "New lead assigned to you | Eshbelia"
    assert "Mohamed Ahmed has been assigned to you." in english.text
    assert 'dir="ltr"' in english.html
    assert f"{base}/en/leads/{lead['id']}" in english.html
    # Sent once: a second run finds nothing.
    assert await send_pending_emails(db_session, mailer, now) == 0
    statuses = await db_session.scalars(
        select(Notification.email_status).where(Notification.kind == "lead.assigned")
    )
    assert set(statuses.all()) == {EmailStatus.SENT}

    # A mail server that keeps failing: retried, then given up.
    await _assign(crm, admin, lead, teams["a2"])
    await _assign(crm, admin, lead, agent)
    broken = MemoryMailer(fail="connection refused")
    for _ in range(MAX_EMAIL_ATTEMPTS):
        assert await send_pending_emails(db_session, broken, now) == 0
    failed = await db_session.scalar(
        select(Notification)
        .where(Notification.email_status == EmailStatus.FAILED)
        .execution_options(populate_existing=True)
    )
    assert failed is not None
    assert (failed.email_attempts, failed.email_error) == (MAX_EMAIL_ATTEMPTS, "connection refused")

    # Too old to be useful, or for someone who left: closed without sending.
    await _assign(crm, admin, lead, teams["a2"])
    await _assign(crm, admin, lead, agent)
    await db_session.execute(
        update(Notification)
        .where(Notification.email_status == EmailStatus.PENDING, Notification.user_id == agent.id)
        .values(created_at=now - timedelta(days=2))
    )
    await db_session.execute(update(User).where(User.id == teams["a2"].id).values(is_active=False))
    await db_session.commit()
    assert await send_pending_emails(db_session, mailer, now) == 0
    errors = await db_session.scalars(
        select(Notification.email_error).where(
            Notification.email_status == EmailStatus.FAILED,
            Notification.email_error != "connection refused",
        )
    )
    assert sorted(e or "" for e in errors.all()) == ["expired", "recipient inactive"]


# ---------------- audiences ----------------


async def test_discount_requests_reach_approvers_within_their_limit(
    crm: Api, admin: User, teams: dict[str, Any], db_session: AsyncSession
) -> None:
    agent = teams["a1"]
    (unit,) = await priced_units(crm, admin, n=1)
    lead = await _lead(crm, agent, unit["project_id"])
    # 3% of 1 200 000: above an agent's 2%, within a manager's 5%.
    contract = await crm.ok(
        agent, "POST", "/contracts", 201,
        json={"lead_id": lead["id"], "unit_id": unit["id"], "discount_amount": "36000"},
    )  # fmt: skip
    assert contract["status"] == "pending_approval"
    told = await _told(db_session, "discount.requested")
    # Their own team's manager, the director and the admin; not the other team, not the agent.
    assert set(told) == {teams["m1"].id, teams["director"].id, admin.id}

    page = await crm.ok(teams["m1"], "GET", "/notifications")
    (item,) = page["items"]
    assert plain(item["body"]) == (
        f"يطلب وكيل 1 خصماً بنسبة 3% على العقد {contract['contract_number']} للعميل محمد أحمد."
    )
    assert item["link"] == f"/contracts/{contract['id']}"

    approvals = await crm.ok(teams["m1"], "GET", "/approvals", params={"status": "pending"})
    request = approvals["items"][0]
    await crm.ok(
        teams["m1"], "POST", f"/approvals/{request['id']}/approve",
        json={"version": request["version"]},
    )  # fmt: skip
    assert set(await _told(db_session, "discount.approved")) == {agent.id}

    # Signing tells Finance (and the admin) there is a new contract to collect.
    contract = await with_plan(
        crm, agent, await crm.ok(agent, "GET", f"/contracts/{contract['id']}")
    )
    await crm.ok(
        agent, "POST", f"/contracts/{contract['id']}/sign", json={"version": contract["version"]}
    )
    assert set(await _told(db_session, "contract.signed")) == {admin.id}  # no finance user here


async def test_cancellation_and_money_notices(
    crm: Api,
    admin: User,
    teams: dict[str, Any],
    finance: User,
    make_user: UserFactory,
    db_session: AsyncSession,
) -> None:
    agent, director = teams["a1"], teams["director"]
    unit, _ = await priced_units(crm, admin)
    company = await _company(crm, admin)
    sami = await _agent(crm, admin, company, PHONE_C)
    broker = await _broker_user(make_user, sami)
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
    assert set(await _told(db_session, "contract.signed")) == {admin.id, finance.id}

    # Finance takes a payment: the agent hears about it; the commission becomes due.
    await _pay(crm, finance, cid, "300000")
    assert set(await _told(db_session, "payment.received")) == {agent.id}
    assert set(await _told(db_session, "commission.eligible")) == {admin.id, finance.id}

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
    # The broker company's portal login hears about its money, and only it.
    assert set(await _told(db_session, "commission.approved")) == {broker.id}
    assert set(await _told(db_session, "commission.paid")) == {broker.id}
    portal = await crm.ok(broker, "GET", "/notifications", params={"lang": "en"})
    paid = next(i for i in portal["items"] if i["kind"] == "commission.paid")
    assert paid["link"] == "/portal/commissions"
    assert plain(paid["body"]) == (
        f"The commission on contract {contract['contract_number']} has been paid: "
        "EGP 24,000.00 (reference TRX-1)."
    )

    # A cancellation request goes to whoever can approve it, not to the requester.
    reasons = await crm.ok(agent, "GET", "/cancellation-reasons")
    contract = await crm.ok(agent, "GET", f"/contracts/{cid}")
    cancellation = await crm.ok(
        agent, "POST", f"/contracts/{cid}/cancellations", 201,
        json={"contract_version": contract["version"], "reason_id": reasons[0]["id"]},
    )  # fmt: skip
    assert set(await _told(db_session, "cancellation.requested")) == {director.id, admin.id}

    await crm.ok(
        director, "POST", f"/cancellations/{cancellation['id']}/approve",
        json={"version": cancellation["version"]},
    )  # fmt: skip
    assert set(await _told(db_session, "cancellation.approved")) == {agent.id}
    assert set(await _told(db_session, "refund.due")) == {admin.id, finance.id}
    assert set(await _told(db_session, "commission.clawback_due")) == {admin.id, finance.id}
    body = (await crm.ok(finance, "GET", "/notifications", params={"lang": "en"}))["items"]
    refund = next(i for i in body if i["kind"] == "refund.due")
    assert plain(refund["body"]) == (
        f"EGP 270,000.00 must be refunded to محمد أحمد after contract "
        f"{contract['contract_number']} was cancelled."
    )
    clawback = next(i for i in body if i["kind"] == "commission.clawback_due")
    assert clawback["link"] == "/commissions"


# ---------------- reminder jobs ----------------


async def test_deadline_and_installment_reminders(
    crm: Api, admin: User, teams: dict[str, Any], db_session: AsyncSession
) -> None:
    agent, manager = teams["a1"], teams["m1"]
    held, reserved = await priced_units(crm, admin)
    holder = await _lead(crm, agent, held["project_id"])
    hold = await crm.ok(
        agent, "POST", "/holds", 201, json={"unit_id": held["id"], "lead_id": holder["id"]}
    )
    other = await _lead(crm, agent, reserved["project_id"], phone=PHONE_B)
    reservation = await _reserve(crm, agent, reserved, other)

    # A manager gives the agent a task: announced now, reminded an hour before.
    due = datetime.now(UTC) + timedelta(days=3)
    task = await crm.ok(
        manager, "POST", "/activities", 201,
        json={"type": "task", "lead_id": other["id"], "subject": "اتصل بالعميل",
              "due_at": due.isoformat(), "assigned_to_id": str(agent.id)},
    )  # fmt: skip
    assert set(await _told(db_session, "task.assigned")) == {agent.id}

    # Nothing is close yet.
    now = datetime.now(UTC)
    assert (await send_deadline_reminders(db_session, now)).total == 0

    hold_end = datetime.fromisoformat(hold["expires_at"])
    run = await send_deadline_reminders(db_session, hold_end - timedelta(hours=1))
    assert (run.holds, run.tasks) == (1, 0)
    assert (await _told(db_session, "hold.expiring")) == Counter({agent.id: 1})
    again = await send_deadline_reminders(db_session, hold_end - timedelta(minutes=30))
    assert again.holds == 0  # told once

    reservation_end = datetime.fromisoformat(reservation["expires_at"])
    run = await send_deadline_reminders(db_session, reservation_end - timedelta(days=1))
    assert run.reservations == 1
    # Extending it re-arms the reminder for the new end.
    reservation = await crm.ok(agent, "GET", f"/reservations/{reservation['id']}")
    later = reservation_end + timedelta(days=5)
    await crm.ok(
        agent, "PATCH", f"/reservations/{reservation['id']}",
        json={"version": reservation["version"], "expires_at": later.isoformat()},
    )  # fmt: skip
    run = await send_deadline_reminders(db_session, later - timedelta(days=1))
    assert run.reservations == 1
    assert (await _told(db_session, "reservation.expiring"))[agent.id] == 2

    run = await send_deadline_reminders(db_session, due - timedelta(minutes=30))
    assert run.tasks == 1
    # Moving the task re-arms it too.
    task = await crm.ok(agent, "GET", f"/activities/{task['id']}")
    moved = due + timedelta(days=1)
    await crm.ok(
        manager, "PATCH", f"/activities/{task['id']}",
        json={"version": task["version"], "due_at": moved.isoformat()},
    )  # fmt: skip
    assert (await send_deadline_reminders(db_session, moved - timedelta(minutes=10))).tasks == 1
    assert (await _told(db_session, "task.due"))[agent.id] == 2

    # An installment due in five days is announced to the contract's agent, once.
    unit, _ = await priced_units(crm, admin, code="SD9")
    buyer = await _lead(crm, agent, unit["project_id"], phone=PHONE_C)
    contract = await crm.ok(
        agent, "POST", "/contracts", 201, json={"lead_id": buyer["id"], "unit_id": unit["id"]}
    )
    await crm.ok(
        agent, "PUT", f"/contracts/{contract['id']}/payment-plan",
        json={"version": contract["version"], "start_date": TODAY.isoformat(), "lines": [
            {"kind": "down_payment", "due_date": TODAY.isoformat(), "amount": "200000"},
            {"kind": "installment", "due_date": (TODAY + timedelta(days=5)).isoformat(),
             "amount": "100000"},
            {"kind": "installment", "due_date": (TODAY + timedelta(days=60)).isoformat(),
             "amount": str(int(float(contract["net_price"])) - 300000)},
        ]},
    )  # fmt: skip
    contract = await crm.ok(agent, "GET", f"/contracts/{contract['id']}")
    await crm.ok(
        agent, "POST", f"/contracts/{contract['id']}/sign", json={"version": contract["version"]}
    )
    run = await send_installment_reminders(db_session, now)
    assert run.installments == 2  # today's down payment and the one in five days
    assert (await send_installment_reminders(db_session, now)).installments == 0
    told = await db_session.scalars(
        select(Notification.params["on"].astext)
        .where(Notification.kind == "installment.due_soon")
        .order_by(Notification.params["on"].astext)
    )
    assert told.all() == [TODAY.isoformat(), (TODAY + timedelta(days=5)).isoformat()]
    count = await db_session.scalar(
        select(func.count()).select_from(Notification).where(Notification.user_id == manager.id)
    )
    assert count == 0  # the manager acted, and was never addressed
