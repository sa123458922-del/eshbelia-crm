from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.models import Notification
from app.modules.pipeline.models import SiteVisit
from app.modules.pipeline.reminders import send_visit_reminders
from app.modules.users.models import User
from tests.integration.conftest import PHONE_A, PHONE_B, Api, project_for

pytestmark = pytest.mark.integration


def _at(**delta: float) -> str:
    return (datetime.now(UTC) + timedelta(**delta)).isoformat()


async def _err(crm: Api, user: User, method: str, url: str, status: int, **kw: Any) -> str:
    resp = await crm.call(user, method, url, **kw)
    assert resp.status_code == status, resp.text
    return str(resp.json()["code"])


async def _reason(crm: Api, user: User, code: str = "price_too_high") -> str:
    reasons = await crm.ok(user, "GET", "/lost-reasons")
    return str(next(r["id"] for r in reasons if r["code"] == code))


async def _move(crm: Api, user: User, lead: dict[str, Any], stage: str, **kw: Any) -> Any:
    return await crm.ok(
        user,
        "PATCH",
        f"/leads/{lead['id']}/stage",
        json={"version": lead["version"], "stage": stage, **kw},
    )


async def _lead_with_project(crm: Api, user: User, admin: User, phone: str = PHONE_A) -> Any:
    project = await project_for(crm, admin)
    return await crm.lead(
        user,
        interest_project_id=project["id"],
        contact={"full_name_ar": "محمد أحمد", "phones": [{"phone": phone}]},
    )


# ---------------- stages ----------------


async def test_stage_moves_write_history_and_guard_system_stages(
    crm: Api, teams: dict[str, Any], db_session: AsyncSession
) -> None:
    agent = teams["a1"]
    lead = await crm.lead(agent)
    same = await _move(crm, agent, lead, "new")
    assert same["version"] == lead["version"]  # dropping on its own column changes nothing

    qualified = await _move(crm, agent, lead, "qualified", note="ميزانية واضحة")
    assert qualified["stage"] == "qualified"

    for target in ("reservation", "contract", "won"):
        code = await _err(
            crm,
            agent,
            "PATCH",
            f"/leads/{lead['id']}/stage",
            422,
            json={"version": qualified["version"], "stage": target},
        )
        assert code == "STAGE_SYSTEM_MANAGED"

    # A lead a sales event put in reservation can't be dragged out either.
    await db_session.execute(
        text("UPDATE leads SET stage = 'reservation' WHERE id = :i"), {"i": lead["id"]}
    )
    code = await _err(
        crm,
        agent,
        "PATCH",
        f"/leads/{lead['id']}/stage",
        422,
        json={"version": qualified["version"], "stage": "negotiation"},
    )
    assert code == "STAGE_SYSTEM_MANAGED"

    stale = await _err(
        crm,
        agent,
        "PATCH",
        f"/leads/{lead['id']}/stage",
        409,
        json={"version": lead["version"], "stage": "contacted"},
    )
    assert stale == "VERSION_CONFLICT"

    history = (
        await db_session.execute(
            text(
                "SELECT from_stage, to_stage, note, seconds_in_prev_stage IS NOT NULL "
                "FROM lead_stage_history WHERE lead_id = :i ORDER BY changed_at"
            ),
            {"i": lead["id"]},
        )
    ).all()
    assert [tuple(r) for r in history] == [
        (None, "new", None, False),
        ("new", "qualified", "ميزانية واضحة", True),
    ]

    # Another team's agent can't see, let alone move, the lead.
    code = await _err(
        crm,
        teams["b1"],
        "PATCH",
        f"/leads/{lead['id']}/stage",
        404,
        json={"version": qualified["version"], "stage": "contacted"},
    )
    assert code == "LEAD_NOT_FOUND"


async def test_lost_needs_a_choosable_reason_and_cancels_the_visit(
    crm: Api, teams: dict[str, Any], admin: User
) -> None:
    agent = teams["a1"]
    lead = await _lead_with_project(crm, agent, admin)
    visit = await crm.ok(
        agent,
        "POST",
        "/site-visits",
        201,
        json={"lead_id": lead["id"], "scheduled_at": _at(days=1)},
    )
    url = f"/leads/{lead['id']}/stage"
    body = {"version": lead["version"], "stage": "lost"}
    assert await _err(crm, agent, "PATCH", url, 422, json=body) == "LOST_REASON_REQUIRED"
    system_reason = await _reason(crm, agent, "contract_cancelled")
    code = await _err(crm, agent, "PATCH", url, 422, json={**body, "lost_reason_id": system_reason})
    assert code == "LOST_REASON_INVALID"

    lost = await _move(
        crm, agent, lead, "lost", lost_reason_id=await _reason(crm, agent), lost_notes="غالي"
    )
    assert lost["stage"] == "lost"
    assert lost["lost_reason"]["name_ar"] == "السعر أعلى من ميزانيته"
    assert lost["lost_notes"] == "غالي"
    closed = await crm.ok(agent, "GET", f"/site-visits/{visit['id']}")
    assert (closed["status"], closed["cancel_reason"]) == ("cancelled", "السعر أعلى من ميزانيته")

    # A visit can't be booked on a closed lead.
    code = await _err(
        crm,
        agent,
        "POST",
        "/site-visits",
        422,
        json={"lead_id": lead["id"], "scheduled_at": _at(days=2)},
    )
    assert code == "LEAD_CLOSED"

    # Reopening clears the reason, unless the contact has another open lead meanwhile.
    reopened = await _move(crm, agent, lost, "contacted")
    assert (reopened["lost_reason_id"], reopened["lost_notes"]) == (None, None)
    lost_again = await _move(crm, agent, reopened, "lost", lost_reason_id=await _reason(crm, agent))
    await crm.lead(
        agent, contact_id=lead["contact_id"], interest_project_id=lead["interest_project_id"]
    )
    code = await _err(
        crm,
        agent,
        "PATCH",
        url,
        409,
        json={"version": lost_again["version"], "stage": "contacted"},
    )
    assert code == "OPEN_LEAD_EXISTS"


async def test_lost_reasons_are_managed_by_admins(
    crm: Api, teams: dict[str, Any], admin: User
) -> None:
    reasons = await crm.ok(teams["a1"], "GET", "/lost-reasons")
    assert len(reasons) == 10
    assert reasons[-1]["code"] == "contract_cancelled"
    assert reasons[-1]["is_system"]

    body = {"name_ar": "يبحث عن تشطيب كامل", "name_en": "Wants fully finished"}
    assert (
        await crm.call(teams["director"], "POST", "/lost-reasons", json=body)
    ).status_code == 403
    created = await crm.ok(admin, "POST", "/lost-reasons", 201, json=body)
    assert await _err(crm, admin, "POST", "/lost-reasons", 409, json=body) == "CODE_TAKEN"

    url = f"/lost-reasons/{created['id']}"
    off = await crm.ok(
        admin, "PATCH", url, json={"version": created["version"], "is_active": False}
    )
    assert not off["is_active"]
    active = await crm.ok(admin, "GET", "/lost-reasons")
    assert created["id"] not in {r["id"] for r in active}
    everything = await crm.ok(admin, "GET", "/lost-reasons?include_inactive=true")
    assert created["id"] in {r["id"] for r in everything}

    system = reasons[-1]
    code = await _err(
        crm,
        admin,
        "PATCH",
        f"/lost-reasons/{system['id']}",
        422,
        json={"version": system["version"], "is_active": False},
    )
    assert code == "LOST_REASON_INVALID"
    renamed = await crm.ok(
        admin,
        "PATCH",
        f"/lost-reasons/{system['id']}",
        json={"version": system["version"], "name_en": "Contract cancelled (system)"},
    )
    assert renamed["name_en"] == "Contract cancelled (system)"
    missing = await _err(
        crm, admin, "PATCH", f"/lost-reasons/{uuid.uuid4()}", 404, json={"version": 1}
    )
    assert missing == "LOST_REASON_NOT_FOUND"


async def test_board_groups_leads_by_stage_with_next_steps(
    crm: Api, teams: dict[str, Any], admin: User, db_session: AsyncSession
) -> None:
    agent = teams["a1"]
    first = await _lead_with_project(crm, agent, admin)
    second = await crm.lead(
        agent, contact={"full_name_ar": "سعيد علي", "phones": [{"phone": PHONE_B}]}
    )
    second = await _move(crm, agent, second, "qualified")
    await crm.ok(
        agent,
        "POST",
        "/site-visits",
        201,
        json={"lead_id": first["id"], "scheduled_at": _at(days=1)},
    )
    await crm.ok(
        agent,
        "POST",
        "/activities",
        201,
        json={
            "type": "task",
            "lead_id": first["id"],
            "subject": "اتصال متابعة",
            "due_at": _at(hours=3),
        },
    )
    await crm.lead(
        teams["b1"], contact={"full_name_ar": "فريق آخر", "phones": [{"phone": "01098765432"}]}
    )

    board = await crm.ok(agent, "GET", "/pipeline/board")
    columns = {c["stage"]: c for c in board["columns"]}
    assert list(columns) == [
        "new",
        "contacted",
        "qualified",
        "site_visit",
        "negotiation",
        "reservation",
        "contract",
        "won",
        "lost",
    ]
    assert [s for s, c in columns.items() if c["system_managed"]] == [
        "reservation",
        "contract",
        "won",
    ]
    assert (columns["new"]["total"], columns["qualified"]["total"]) == (1, 1)  # own leads only
    card = columns["new"]["items"][0]
    assert card["next_visit_at"] is not None
    assert card["next_task_due_at"] is not None
    # Cards carry the version, so the board can move them without loading each lead.
    moved = await _move(crm, agent, card, "contacted")
    assert moved["version"] == card["version"] + 1
    await _move(crm, agent, moved, "new")

    everyone = await crm.ok(admin, "GET", "/pipeline/board?per_column=1")
    assert {c["stage"]: c["total"] for c in everyone["columns"]}["new"] == 2
    assert len(next(c for c in everyone["columns"] if c["stage"] == "new")["items"]) == 1

    # Closed columns show only recent leads.
    lost = await _move(crm, agent, second, "lost", lost_reason_id=await _reason(crm, agent))
    await db_session.execute(
        text("UPDATE leads SET stage_changed_at = now() - interval '60 days' WHERE id = :i"),
        {"i": lost["id"]},
    )
    recent = await crm.ok(agent, "GET", "/pipeline/board?closed_within_days=30")
    assert {c["stage"]: c["total"] for c in recent["columns"]}["lost"] == 0
    older = await crm.ok(agent, "GET", "/pipeline/board?closed_within_days=90")
    assert {c["stage"]: c["total"] for c in older["columns"]}["lost"] == 1


# ---------------- site visits ----------------


async def test_visit_booking_rules(crm: Api, teams: dict[str, Any], admin: User) -> None:
    agent = teams["a1"]
    lead = await _lead_with_project(crm, agent, admin)
    url = "/site-visits"
    past = {"lead_id": lead["id"], "scheduled_at": _at(hours=-2)}
    assert await _err(crm, agent, "POST", url, 422, json=past) == "VISIT_IN_PAST"

    when = _at(days=1)
    visit = await crm.ok(
        agent, "POST", url, 201, json={"lead_id": lead["id"], "scheduled_at": when}
    )
    assert visit["project_id"] == lead["interest_project_id"]
    assert visit["agent_id"] == str(agent.id)
    assert visit["contact_name_ar"] == "محمد أحمد"
    assert visit["agent_name"] == "وكيل 1"
    again = {"lead_id": lead["id"], "scheduled_at": _at(days=2)}
    assert await _err(crm, agent, "POST", url, 409, json=again) == "VISIT_ALREADY_SCHEDULED"

    # The same agent, half an hour later, for another lead: double-booked.
    other = await crm.lead(
        agent,
        interest_project_id=lead["interest_project_id"],
        contact={"full_name_ar": "سعيد علي", "phones": [{"phone": PHONE_B}]},
    )
    clash = {
        "lead_id": other["id"],
        "scheduled_at": (datetime.fromisoformat(when) + timedelta(minutes=30)).isoformat(),
    }
    assert await _err(crm, agent, "POST", url, 409, json=clash) == "VISIT_AGENT_BUSY"
    both = await crm.ok(agent, "POST", url, 201, json={**clash, "allow_overlap": True})

    # No project on the lead and none given.
    bare = await crm.lead(
        agent, contact={"full_name_ar": "بلا مشروع", "phones": [{"phone": "01098765432"}]}
    )
    code = await _err(
        crm, agent, "POST", url, 422, json={"lead_id": bare["id"], "scheduled_at": _at(days=1)}
    )
    assert code == "PROJECT_NOT_FOUND"

    # Agents of another team can't be booked by an agent.
    code = await _err(
        crm,
        agent,
        "POST",
        url,
        422,
        json={
            "lead_id": bare["id"],
            "project_id": lead["interest_project_id"],
            "agent_id": str(teams["b1"].id),
            "scheduled_at": _at(days=3),
        },
    )
    assert code == "ASSIGNEE_INVALID"

    listed = await crm.ok(agent, "GET", f"{url}?status=scheduled")
    assert [v["id"] for v in listed["items"]] == [visit["id"], both["id"]]
    assert (await crm.ok(teams["b1"], "GET", url))["total"] == 0


async def test_reschedule_and_close_a_visit(
    crm: Api, teams: dict[str, Any], admin: User, db_session: AsyncSession
) -> None:
    agent = teams["a1"]
    lead = await _lead_with_project(crm, agent, admin)
    visit = await crm.ok(
        agent,
        "POST",
        "/site-visits",
        201,
        json={"lead_id": lead["id"], "scheduled_at": _at(days=1)},
    )
    url = f"/site-visits/{visit['id']}"
    await db_session.execute(
        text("UPDATE site_visits SET reminder_24h_sent_at = now() WHERE id = :i"),
        {"i": visit["id"]},
    )
    moved = await crm.ok(
        agent,
        "PATCH",
        url,
        json={
            "version": visit["version"],
            "scheduled_at": _at(days=2),
            "duration_min": 90,
            "agent_id": str(teams["a2"].id),
            "notes": "بعد صلاة الجمعة",
        },
    )
    assert (moved["reschedule_count"], moved["duration_min"], moved["agent_id"]) == (
        1,
        90,
        str(teams["a2"].id),
    )
    sent = await db_session.scalar(
        select(SiteVisit.reminder_24h_sent_at).where(SiteVisit.id == uuid.UUID(visit["id"]))
    )
    assert sent is None  # the new time is reminded again

    early = {"version": moved["version"], "status": "completed"}
    assert await _err(crm, agent, "POST", f"{url}/close", 422, json=early) == "VISIT_NOT_DUE"
    no_reason = await crm.call(
        agent, "POST", f"{url}/close", json={"version": moved["version"], "status": "cancelled"}
    )
    assert no_reason.status_code == 422

    await db_session.execute(
        text("UPDATE site_visits SET scheduled_at = now() - interval '2 hours' WHERE id = :i"),
        {"i": visit["id"]},
    )
    done = await crm.ok(
        agent,
        "POST",
        f"{url}/close",
        json={"version": moved["version"], "status": "completed", "outcome_notes": "أعجبه"},
    )
    assert (done["status"], done["outcome_notes"]) == ("completed", "أعجبه")
    after = await crm.ok(agent, "GET", f"/leads/{lead['id']}")
    assert after["stage"] == "site_visit"  # moved forward by the visit
    assert after["last_activity_at"] is not None

    code = await _err(
        crm, agent, "PATCH", url, 422, json={"version": done["version"], "notes": "x"}
    )
    assert code == "VISIT_NOT_SCHEDULED"
    assert await _err(crm, agent, "GET", f"/site-visits/{uuid.uuid4()}", 404) == "VISIT_NOT_FOUND"


async def test_visit_reminders_are_sent_once_per_window(
    crm: Api, teams: dict[str, Any], admin: User, db_session: AsyncSession
) -> None:
    agent = teams["a1"]
    lead = await _lead_with_project(crm, agent, admin)
    visit = await crm.ok(
        agent,
        "POST",
        "/site-visits",
        201,
        json={"lead_id": lead["id"], "scheduled_at": _at(hours=20)},
    )
    soon = await crm.lead(
        agent,
        interest_project_id=lead["interest_project_id"],
        contact={"full_name_ar": "سعيد علي", "phones": [{"phone": PHONE_B}]},
    )
    await crm.ok(
        agent,
        "POST",
        "/site-visits",
        201,
        json={"lead_id": soon["id"], "scheduled_at": _at(minutes=40), "allow_overlap": True},
    )
    now = datetime.now(UTC)
    assert await send_visit_reminders(db_session, now) == 2
    sent = await _reminders(db_session)
    assert sorted(n.params["window"] for n in sent) == ["1h", "24h"]
    assert {n.user_id for n in sent} == {agent.id}
    assert await send_visit_reminders(db_session, now) == 0

    # 19½ hours later the first visit is within the hour: one more notice.
    later = now + timedelta(hours=19, minutes=30)
    assert await send_visit_reminders(db_session, later) == 1
    (new,) = [n for n in await _reminders(db_session) if n not in sent]
    assert (str(new.entity_id), new.params["window"]) == (visit["lead_id"], "1h")
    assert await send_visit_reminders(db_session, later) == 0


async def _reminders(session: AsyncSession) -> list[Notification]:
    rows = await session.scalars(select(Notification).where(Notification.kind == "visit.reminder"))
    return list(rows.all())


# ---------------- activities ----------------


async def test_logging_a_conversation_moves_a_new_lead_forward(
    crm: Api, teams: dict[str, Any]
) -> None:
    agent = teams["a1"]
    lead = await crm.lead(agent)
    missed = await crm.ok(
        agent,
        "POST",
        "/activities",
        201,
        json={"type": "call", "lead_id": lead["id"], "call_outcome": "no_answer"},
    )
    assert missed["contact_id"] == lead["contact_id"]  # filled from the lead
    after_missed = await crm.ok(agent, "GET", f"/leads/{lead['id']}")
    assert after_missed["stage"] == "new"
    assert after_missed["last_activity_at"] is not None

    await crm.ok(
        agent,
        "POST",
        "/activities",
        201,
        json={
            "type": "call",
            "lead_id": lead["id"],
            "direction": "outbound",
            "call_outcome": "answered",
            "duration_sec": 180,
            "body": "مهتم بشقة 3 غرف",
            "occurred_at": _at(minutes=-30),
        },
    )
    after_call = await crm.ok(agent, "GET", f"/leads/{lead['id']}")
    assert after_call["stage"] == "contacted"

    future = {"type": "call", "lead_id": lead["id"], "occurred_at": _at(days=1)}
    assert await _err(crm, agent, "POST", "/activities", 422, json=future) == "ACTIVITY_IN_FUTURE"
    for bad in (
        {"type": "note", "lead_id": lead["id"]},  # a note needs text
        {"type": "task", "lead_id": lead["id"], "subject": "x"},  # a task needs a due time
        {"type": "whatsapp", "lead_id": lead["id"], "call_outcome": "busy"},
        {"type": "call", "lead_id": lead["id"], "due_at": _at(days=1)},
        {"type": "note", "body": "بدون عميل"},
        {"type": "inquiry", "lead_id": lead["id"]},
    ):
        assert (await crm.call(agent, "POST", "/activities", json=bad)).status_code == 422, bad
    wrong = {"type": "note", "lead_id": lead["id"], "contact_id": str(uuid.uuid4()), "body": "x"}
    assert (await crm.call(agent, "POST", "/activities", json=wrong)).status_code == 422
    missing_unit = {
        "type": "note",
        "lead_id": lead["id"],
        "unit_id": str(uuid.uuid4()),
        "body": "x",
    }
    assert await _err(crm, agent, "POST", "/activities", 422, json=missing_unit) == "UNIT_NOT_FOUND"

    note = await crm.ok(
        agent,
        "POST",
        "/activities",
        201,
        json={"type": "note", "contact_id": lead["contact_id"], "body": "يفضل التواصل مساءً"},
    )
    assert note["lead_id"] is None
    viewer_try = await crm.call(
        teams["viewer"],
        "POST",
        "/activities",
        json={"type": "note", "body": "x", "lead_id": lead["id"]},
    )
    assert viewer_try.status_code == 403


async def test_tasks_owners_editing_and_lists(crm: Api, teams: dict[str, Any]) -> None:
    agent, manager = teams["a1"], teams["m1"]
    lead = await crm.lead(agent)
    task_body = {
        "type": "task",
        "lead_id": lead["id"],
        "subject": "إرسال عرض السعر",
        "due_at": _at(hours=-1),
        "priority": "high",
    }
    for_other = {**task_body, "assigned_to_id": str(teams["a2"].id)}
    assert (await crm.call(agent, "POST", "/activities", json=for_other)).status_code == 403
    task = await crm.ok(
        manager, "POST", "/activities", 201, json={**task_body, "assigned_to_id": str(agent.id)}
    )
    assert (task["assigned_to_name"], task["created_by_name"]) == ("وكيل 1", "مدير 1")
    outside = {**task_body, "assigned_to_id": str(teams["b1"].id)}
    assert await _err(crm, manager, "POST", "/activities", 422, json=outside) == "ASSIGNEE_INVALID"

    overdue = await crm.ok(agent, "GET", "/activities?mine=true&task_status=overdue")
    assert [t["id"] for t in overdue["items"]] == [task["id"]]

    url = f"/activities/{task['id']}"
    # The owner may tick it, but not rewrite the manager's task.
    rewrite = {"version": task["version"], "subject": "غير ذلك"}
    assert (await crm.call(agent, "PATCH", url, json=rewrite)).status_code == 403
    done = await crm.ok(agent, "PATCH", url, json={"version": task["version"], "completed": True})
    assert done["completed_at"] is not None
    assert done["completed_by_name"] == "وكيل 1"
    assert (await crm.ok(agent, "GET", "/activities?mine=true&task_status=open"))["total"] == 0
    assert (await crm.ok(agent, "GET", "/activities?task_status=done"))["total"] == 1
    reopened = await crm.ok(
        manager,
        "PATCH",
        url,
        json={"version": done["version"], "completed": False, "due_at": _at(days=1)},
    )
    assert reopened["completed_at"] is None
    no_due = {"version": reopened["version"], "due_at": None}
    assert (await crm.call(manager, "PATCH", url, json=no_due)).status_code == 422

    call = await crm.ok(
        agent, "POST", "/activities", 201, json={"type": "call", "lead_id": lead["id"]}
    )
    call_url = f"/activities/{call['id']}"
    tick = {"version": call["version"], "completed": True}
    assert (await crm.call(agent, "PATCH", call_url, json=tick)).status_code == 422
    edited = await crm.ok(
        agent,
        "PATCH",
        call_url,
        json={"version": call["version"], "call_outcome": "busy", "occurred_at": _at(hours=-2)},
    )
    assert edited["call_outcome"] == "busy"
    not_call = await crm.ok(
        agent, "POST", "/activities", 201, json={"type": "whatsapp", "lead_id": lead["id"]}
    )
    outcome = {"version": not_call["version"], "call_outcome": "busy"}
    assert (
        await crm.call(agent, "PATCH", f"/activities/{not_call['id']}", json=outcome)
    ).status_code == 422

    # Another agent of the team doesn't see agent1's lead activities; the manager does.
    assert (await crm.call(teams["a2"], "GET", call_url)).status_code == 404
    assert (await crm.ok(manager, "GET", f"/activities?lead_id={lead['id']}"))["total"] == 3

    assert (
        await crm.call(teams["a2"], "DELETE", f"{call_url}?version={edited['version']}")
    ).status_code == 404
    deleted = await crm.call(agent, "DELETE", f"{call_url}?version={edited['version']}")
    assert deleted.status_code == 204
    assert (await crm.call(agent, "GET", call_url)).status_code == 404


async def test_captured_inquiries_are_read_only_activities(
    crm: Api, teams: dict[str, Any], admin: User, db_session: AsyncSession
) -> None:
    created = await crm.ok(
        admin, "POST", "/api-clients", 201, json={"name": "site", "default_source": "website"}
    )
    body = {"name": "سارة", "phone": PHONE_A, "message": "عايزة شقة"}
    headers = {"X-API-Key": created["api_key"]}
    first = await crm.ok(None, "POST", "/public/leads", 201, json=body, headers=headers)
    lead_id = first["reference"]
    lead = await crm.ok(admin, "GET", f"/leads/{lead_id}")
    assert lead["assigned_to_id"] is None  # no project, no route: nobody to tell yet
    agent = teams["a1"]
    await crm.ok(
        admin, "POST", f"/leads/{lead_id}/assign",
        json={"version": lead["version"], "assigned_to_id": str(agent.id)},
    )  # fmt: skip
    await crm.ok(None, "POST", "/public/leads", 200, json=body, headers=headers)
    told = await db_session.execute(
        select(Notification.user_id, Notification.kind).where(
            Notification.entity_id == uuid.UUID(lead_id)
        )
    )
    assert sorted((user_id, kind) for user_id, kind in told) == [
        (agent.id, "lead.assigned"),
        (agent.id, "lead.reinquiry"),
    ]

    inquiries = await crm.ok(admin, "GET", f"/activities?lead_id={lead_id}&type=inquiry")
    assert [i["body"] for i in inquiries["items"]] == ["عايزة شقة", "عايزة شقة"]
    inquiry = inquiries["items"][0]
    url = f"/activities/{inquiry['id']}"
    change = {"version": inquiry["version"], "body": "x"}
    assert await _err(crm, admin, "PATCH", url, 422, json=change) == "ACTIVITY_READ_ONLY"
    gone = await _err(crm, admin, "DELETE", f"{url}?version={inquiry['version']}", 422)
    assert gone == "ACTIVITY_READ_ONLY"


# ---------------- timeline ----------------


async def test_lead_and_contact_timelines(
    crm: Api, teams: dict[str, Any], admin: User, db_session: AsyncSession
) -> None:
    agent, manager = teams["a1"], teams["m1"]
    lead = await _lead_with_project(crm, agent, admin)
    await crm.ok(
        agent,
        "POST",
        "/activities",
        201,
        json={"type": "call", "lead_id": lead["id"], "call_outcome": "answered"},
    )
    current = await crm.ok(agent, "GET", f"/leads/{lead['id']}")
    await crm.ok(
        manager,
        "POST",
        f"/leads/{lead['id']}/assign",
        json={"version": current["version"], "assigned_to_id": str(teams["a2"].id)},
    )
    await crm.ok(
        manager,
        "POST",
        "/site-visits",
        201,
        json={"lead_id": lead["id"], "scheduled_at": _at(days=1)},
    )

    page = await crm.ok(manager, "GET", f"/leads/{lead['id']}/timeline")
    kinds = [i["kind"] for i in page["items"]]
    assert kinds[0] == "visit"  # tomorrow's visit is the newest entry
    assert sorted(kinds) == ["activity", "change", "stage", "stage", "visit"]
    times = [i["at"] for i in page["items"]]
    assert times == sorted(times, reverse=True)
    change = next(i for i in page["items"] if i["kind"] == "change")
    assert change["change"]["fields"] == ["assigned_to_id"]
    assert (change["change"]["assigned_from_name"], change["change"]["assigned_to_name"]) == (
        "وكيل 1",
        "وكيل 2",
    )
    assert change["actor_name"] == "مدير 1"
    stages = [i["stage"] for i in page["items"] if i["kind"] == "stage"]
    assert stages[0]["is_system"]  # moved to contacted by the call
    assert (stages[0]["from_stage"], stages[0]["to_stage"]) == ("new", "contacted")
    assert stages[1]["from_stage"] is None
    assert page["items"][0]["visit"]["agent_name"] == "وكيل 2"

    only = await crm.ok(manager, "GET", f"/leads/{lead['id']}/timeline?kind=activity&size=1")
    assert (only["total"], only["pages"]) == (1, 1)

    # The contact's timeline spans their leads, plus notes on the contact itself.
    second = await crm.lead(manager, contact_id=lead["contact_id"])
    await crm.ok(
        manager,
        "POST",
        "/activities",
        201,
        json={"type": "note", "contact_id": lead["contact_id"], "body": "عميل مميز"},
    )
    contact_page = await crm.ok(manager, "GET", f"/contacts/{lead['contact_id']}/timeline")
    assert contact_page["total"] == 7
    assert {i["lead_id"] for i in contact_page["items"]} == {lead["id"], second["id"], None}

    # agent1 no longer owns the lead: it isn't theirs to read.
    code = await _err(crm, agent, "GET", f"/leads/{lead['id']}/timeline", 404)
    assert code == "LEAD_NOT_FOUND"

    # A merge carries the contact's activities over.
    other = await crm.contact(manager, phone=PHONE_B, full_name_ar="محمد أحمد")
    note = await crm.ok(
        manager,
        "POST",
        "/activities",
        201,
        json={"type": "note", "contact_id": other["id"], "body": "نسخة مكررة"},
    )
    target = await crm.ok(manager, "GET", f"/contacts/{lead['contact_id']}")
    merged = await crm.ok(
        manager,
        "POST",
        f"/contacts/{target['id']}/merge",
        json={
            "source_contact_id": other["id"],
            "source_version": other["version"],
            "target_version": target["version"],
        },
    )
    assert merged["moved"]["activities"] == 1
    moved = await db_session.scalar(
        text("SELECT contact_id FROM activities WHERE id = :i"), {"i": note["id"]}
    )
    assert str(moved) == target["id"]
