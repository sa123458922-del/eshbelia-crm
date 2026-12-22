from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Role
from app.modules.audit.models import AuditLog
from app.modules.contacts.models import Contact, ContactMerge, ContactPhone
from app.modules.integrations.service import sign
from app.modules.users.models import Team, User
from tests.conftest import UserFactory

pytestmark = pytest.mark.integration

Auth = Callable[[User], dict[str, str]]
API = "/api/v1"
PHONE_A = "01012345678"
PHONE_B = "01112345678"
LANDLINE = "048 260 1234"


class Api:
    def __init__(self, http: AsyncClient, auth_for: Auth) -> None:
        self.http = http
        self.auth_for = auth_for

    async def call(self, user: User | None, method: str, url: str, **kw: Any) -> Response:
        headers = {**(self.auth_for(user) if user else {}), **kw.pop("headers", {})}
        return await self.http.request(method, f"{API}{url}", headers=headers, **kw)

    async def ok(
        self, user: User | None, method: str, url: str, expect: int = 200, **kw: Any
    ) -> Any:
        resp = await self.call(user, method, url, **kw)
        assert resp.status_code == expect, resp.text
        return resp.json() if resp.content else None

    async def contact(self, user: User, phone: str = PHONE_A, **kw: Any) -> Any:
        body = {"full_name_ar": "محمد أحمد", "phones": [{"phone": phone}], **kw}
        return await self.ok(user, "POST", "/contacts", 201, json=body)

    async def lead(self, user: User, expect: int = 201, **kw: Any) -> Any:
        body: dict[str, Any] = {"source": "walk_in", **kw}
        if "contact_id" not in body and "contact" not in body:
            body["contact"] = {"full_name_ar": "محمد أحمد", "phones": [{"phone": PHONE_A}]}
        return await self.ok(user, "POST", "/leads", expect, json=body)


@pytest.fixture
def crm(http: AsyncClient, auth_for: Auth) -> Api:
    return Api(http, auth_for)


@pytest.fixture
async def teams(db_session: AsyncSession, make_user: UserFactory) -> dict[str, Any]:
    """Two teams: (manager + 2 agents) and (manager + 1 agent), plus a director."""
    t1, t2 = Team(name_ar="فريق 1"), Team(name_ar="فريق 2")
    db_session.add_all([t1, t2])
    await db_session.commit()
    people = {
        "director": await make_user(Role.SALES_DIRECTOR, full_name_ar="المدير العام"),
        "m1": await make_user(Role.SALES_MANAGER, team_id=t1.id, full_name_ar="مدير 1"),
        "a1": await make_user(
            Role.SALES_AGENT, team_id=t1.id, accepts_leads=True, full_name_ar="وكيل 1"
        ),
        "a2": await make_user(
            Role.SALES_AGENT, team_id=t1.id, accepts_leads=True, full_name_ar="وكيل 2"
        ),
        "m2": await make_user(Role.SALES_MANAGER, team_id=t2.id, full_name_ar="مدير 2"),
        "b1": await make_user(
            Role.SALES_AGENT, team_id=t2.id, accepts_leads=True, full_name_ar="وكيل 3"
        ),
        "viewer": await make_user(Role.VIEWER),
    }
    return {"t1": t1, "t2": t2, **people}


async def _route(crm: Api, admin: User, team: Team | None, *, auto: bool = True) -> None:
    value = {"default_team_id": str(team.id) if team else None, "auto_assign": auto}
    await crm.ok(admin, "PUT", "/settings/lead_routing", json={"value": value})


async def _project(crm: Api, admin: User, code: str = "SD7") -> Any:
    return await crm.ok(
        admin,
        "POST",
        "/projects",
        201,
        json={"code": code, "name_ar": "إشبيلية السابع", "city": "مدينة السادات"},
    )


# ---------------- contacts & duplicates ----------------


async def test_contact_phone_is_normalised_and_searchable(crm: Api, admin: User) -> None:
    created = await crm.contact(
        admin,
        phone="٠١٠ ١٢٣٤ ٥٦٧٨",
        full_name_ar="أحمد إبراهيم",
        email="Ahmed@Example.com",
        national_id="29001011234567",
    )
    assert created["phones"][0] | {"id": None} == {
        "id": None,
        "phone_e164": "+201012345678",
        "kind": "mobile",
        "is_primary": True,
        "is_shared": False,
    }
    assert (created["email"], created["national_id_last4"]) == ("ahmed@example.com", "4567")
    for q in ("احمد ابراهيم", "أحمد", "example.com", "1234 567", "01012345678"):
        page = await crm.ok(admin, "GET", "/contacts", params={"q": q})
        assert [c["id"] for c in page["items"]] == [created["id"]], q
    page = await crm.ok(admin, "GET", "/contacts", params={"q": "محمود"})
    assert page["total"] == 0


async def test_duplicate_phone_is_a_soft_stop_with_matches(crm: Api, admin: User) -> None:
    first = await crm.contact(admin)
    resp = await crm.call(
        admin,
        "POST",
        "/contacts",
        json={"full_name_ar": "شخص آخر", "phones": [{"phone": "+20 10 1234 5678"}]},
    )
    assert resp.status_code == 409
    problem = resp.json()
    assert problem["code"] == "CONTACT_PHONE_EXISTS"
    [match] = problem["matches"]
    assert match["visible"] is True
    assert match["contact_id"] == first["id"]
    assert match["full_name_ar"] == "محمد أحمد"
    check = await crm.ok(admin, "GET", "/contacts/phone-check", params={"phone": PHONE_A})
    assert [m["contact_id"] for m in check["matches"]] == [first["id"]]
    bad = await crm.call(admin, "GET", "/contacts/phone-check", params={"phone": "123"})
    assert bad.json()["code"] == "PHONE_INVALID"


async def test_matches_outside_scope_hide_the_contact(crm: Api, teams: dict[str, Any]) -> None:
    await crm.lead(teams["a1"])  # a1's client
    resp = await crm.call(
        teams["b1"],
        "POST",
        "/contacts",
        json={"full_name_ar": "محاولة", "phones": [{"phone": PHONE_A}]},
    )
    [match] = resp.json()["matches"]
    assert match == {
        "phone_e164": "+201012345678",
        "is_shared": False,
        "visible": False,
        "contact_id": None,
        "full_name_ar": None,
        "full_name_en": None,
        "owner_name": "وكيل 1",
        "open_leads": [],
    }


async def test_shared_number_needs_permission_and_reason(
    crm: Api, teams: dict[str, Any], db_session: AsyncSession
) -> None:
    husband = await crm.lead(
        teams["m1"],
        contact={
            "full_name_ar": "جمال حسين",
            "phones": [{"phone": PHONE_A}, {"phone": LANDLINE, "kind": "landline"}],
        },
    )
    wife = {"full_name_ar": "سهير علي", "phones": [{"phone": PHONE_B}, {"phone": LANDLINE}]}
    refused = await crm.call(
        teams["a1"], "POST", "/contacts", json={**wife, "share_reason": "تليفون المنزل"}
    )
    assert refused.status_code == 403
    created = await crm.ok(
        teams["m1"], "POST", "/contacts", 201, json={**wife, "share_reason": "تليفون المنزل"}
    )
    shared = [p for p in created["phones"] if p["phone_e164"] == "+20482601234"]
    assert shared[0]["is_shared"] is True
    # The flag cascaded onto the husband's row too (composite FK, ON UPDATE CASCADE).
    detail = await crm.ok(teams["m1"], "GET", f"/contacts/{husband['contact']['id']}")
    assert {p["phone_e164"]: p["is_shared"] for p in detail["phones"]}["+20482601234"]

    # A third person on a shared number is not a conflict.
    await crm.ok(
        teams["m1"],
        "POST",
        "/contacts",
        201,
        json={"full_name_ar": "ابن العائلة", "phones": [{"phone": LANDLINE}]},
    )
    blocked = await crm.call(
        teams["m1"], "POST", "/phone-numbers/unshare", json={"phone": LANDLINE}
    )
    assert (blocked.status_code, blocked.json()["code"]) == (409, "PHONE_SHARED_IN_USE")
    audit = await db_session.scalar(
        select(AuditLog).where(
            AuditLog.entity_type == "phone_numbers", AuditLog.reason == "تليفون المنزل"
        )
    )
    assert audit is not None


async def test_unshare_once_one_contact_is_left(crm: Api, admin: User) -> None:
    out = await crm.ok(
        admin, "POST", "/phone-numbers/share", json={"phone": PHONE_A, "reason": "خط الشركة"}
    )
    assert (out["is_shared"], out["contact_count"]) == (True, 0)
    await crm.contact(admin)
    out = await crm.ok(admin, "POST", "/phone-numbers/unshare", json={"phone": PHONE_A})
    assert (out["is_shared"], out["contact_count"]) == (False, 1)
    dup = await crm.call(
        admin, "POST", "/contacts", json={"full_name_ar": "آخر", "phones": [{"phone": PHONE_A}]}
    )
    assert dup.status_code == 409


async def test_database_refuses_a_second_unshared_owner(
    crm: Api, admin: User, db_session: AsyncSession
) -> None:
    first = await crm.contact(admin)
    other = await crm.contact(admin, phone=PHONE_B, full_name_ar="شخص آخر")
    with pytest.raises(DBAPIError, match="uq_contact_phones_phone_unshared"):
        await db_session.execute(
            text(
                "INSERT INTO contact_phones (contact_id, phone_e164, is_shared, kind) "
                "VALUES (:c, '+201012345678', false, 'mobile')"
            ),
            {"c": other["id"]},
        )
    await db_session.rollback()
    assert first["id"]


async def test_phones_add_primary_remove(crm: Api, admin: User) -> None:
    contact = await crm.contact(admin)
    cid = contact["id"]
    second = await crm.ok(
        admin,
        "POST",
        f"/contacts/{cid}/phones",
        201,
        json={"phone": PHONE_B, "kind": "whatsapp", "is_primary": True},
    )
    detail = await crm.ok(admin, "GET", f"/contacts/{cid}")
    assert [(p["phone_e164"], p["is_primary"]) for p in detail["phones"]] == [
        ("+201112345678", True),
        ("+201012345678", False),
    ]
    again = await crm.call(admin, "POST", f"/contacts/{cid}/phones", json={"phone": PHONE_B})
    assert again.json()["code"] == "PHONE_DUPLICATED"
    first_id = detail["phones"][1]["id"]
    await crm.ok(admin, "PATCH", f"/contacts/{cid}/phones/{first_id}", json={"is_primary": True})
    await crm.ok(admin, "DELETE", f"/contacts/{cid}/phones/{first_id}", 204)
    detail = await crm.ok(admin, "GET", f"/contacts/{cid}")
    assert [(p["id"], p["is_primary"]) for p in detail["phones"]] == [(second["id"], True)]
    last = await crm.call(admin, "DELETE", f"/contacts/{cid}/phones/{second['id']}")
    assert last.json()["code"] == "LAST_PHONE"


async def test_contact_update_and_delete_rules(crm: Api, admin: User) -> None:
    contact = await crm.contact(admin)
    updated = await crm.ok(
        admin,
        "PATCH",
        f"/contacts/{contact['id']}",
        json={"version": contact["version"], "city": "منوف", "national_id": "29001011234567"},
    )
    assert (updated["city"], updated["national_id_last4"]) == ("منوف", "4567")
    stale = await crm.call(
        admin, "PATCH", f"/contacts/{contact['id']}", json={"version": 1, "city": "طنطا"}
    )
    assert stale.json()["code"] == "VERSION_CONFLICT"
    nameless = await crm.call(
        admin,
        "PATCH",
        f"/contacts/{contact['id']}",
        json={"version": updated["version"], "full_name_ar": None},
    )
    assert nameless.status_code == 422

    await crm.lead(admin, contact_id=contact["id"])
    blocked = await crm.call(admin, "DELETE", f"/contacts/{contact['id']}")
    assert blocked.json()["code"] == "CONTACT_HAS_LEADS"
    spare = await crm.contact(admin, phone=PHONE_B, full_name_ar="بدون طلبات")
    await crm.ok(admin, "DELETE", f"/contacts/{spare['id']}", 204)
    # Its number is free again.
    await crm.contact(admin, phone=PHONE_B, full_name_ar="رقم جديد")


# ---------------- merge ----------------


async def test_merge_moves_leads_and_phones(
    crm: Api, admin: User, db_session: AsyncSession
) -> None:
    project = await _project(crm, admin)
    target = await crm.lead(admin, contact={"full_name_ar": "محمد", "phones": [{"phone": PHONE_A}]})
    source = await crm.lead(
        admin,
        interest_project_id=project["id"],
        contact={
            "full_name_ar": "محمد أحمد",
            "email": "mo@example.com",
            "city": "منوف",
            "phones": [{"phone": PHONE_B}],
        },
    )
    target_c, source_c = target["contact"], source["contact"]
    result = await crm.ok(
        admin,
        "POST",
        f"/contacts/{target_c['id']}/merge",
        json={
            "source_contact_id": source_c["id"],
            "source_version": source_c["version"],
            "target_version": target_c["version"],
        },
    )
    assert result["moved"] == {"phones": 1, "leads": 1, "referrals": 0}
    merged = result["contact"]
    assert (merged["email"], merged["city"], merged["full_name_ar"]) == (
        "mo@example.com",
        "منوف",
        "محمد",
    )
    assert sorted(p["phone_e164"] for p in merged["phones"]) == ["+201012345678", "+201112345678"]
    assert sum(p["is_primary"] for p in merged["phones"]) == 1

    detail = await crm.ok(admin, "GET", f"/contacts/{target_c['id']}")
    assert len(detail["leads"]) == 2
    gone = await crm.call(admin, "GET", f"/contacts/{source_c['id']}")
    assert gone.status_code == 404
    row = await db_session.scalar(
        select(Contact)
        .where(Contact.id == uuid.UUID(source_c["id"]))
        .execution_options(include_deleted=True)
    )
    assert row is not None
    assert str(row.merged_into_id) == target_c["id"]
    history = await db_session.scalar(select(ContactMerge))
    assert history is not None
    assert history.source_snapshot["phones"] == ["+201112345678"]
    assert "national_id_enc" not in history.source_snapshot


async def test_merge_rules(crm: Api, admin: User, teams: dict[str, Any]) -> None:
    a = await crm.contact(admin)
    b = await crm.contact(admin, phone=PHONE_B, full_name_ar="آخر")
    body = {"source_contact_id": b["id"], "source_version": 1, "target_version": 1}
    agent = await crm.call(teams["a1"], "POST", f"/contacts/{a['id']}/merge", json=body)
    assert agent.status_code == 403
    self_merge = await crm.call(
        admin, "POST", f"/contacts/{a['id']}/merge", json={**body, "source_contact_id": a["id"]}
    )
    assert self_merge.json()["code"] == "CONTACT_MERGE_SELF"
    stale = await crm.call(
        admin, "POST", f"/contacts/{a['id']}/merge", json={**body, "target_version": 9}
    )
    assert stale.json()["code"] == "VERSION_CONFLICT"
    # A manager can't merge a contact they can't see.
    hidden = await crm.call(teams["m1"], "POST", f"/contacts/{a['id']}/merge", json=body)
    assert hidden.json()["code"] == "CONTACT_NOT_FOUND"


# ---------------- leads: create, scope, assignment ----------------


async def test_agent_keeps_the_leads_they_create(crm: Api, teams: dict[str, Any]) -> None:
    lead = await crm.lead(teams["a1"], budget_max="2000000", payment_method="cash")
    assert lead["assigned_to"]["id"] == str(teams["a1"].id)
    assert lead["team"]["id"] == str(teams["t1"].id)
    assert lead["stage"] == "new"
    assert lead["score_breakdown"] == {"source": 25, "budget": 10, "cash": 10}
    assert (lead["score"], lead["temperature"]) == (45, "warm")
    # Agents can't hand leads to others.
    other = await crm.call(
        teams["a1"],
        "POST",
        "/leads",
        json={
            "source": "walk_in",
            "contact": {"full_name_ar": "س", "phones": [{"phone": PHONE_B}]},
            "assigned_to_id": str(teams["a2"].id),
        },
    )
    assert other.status_code in (403, 422)


async def test_one_open_lead_per_contact_and_project(crm: Api, admin: User) -> None:
    project = await _project(crm, admin)
    first = await crm.lead(admin, interest_project_id=project["id"])
    cid = first["contact"]["id"]
    again = await crm.call(
        admin,
        "POST",
        "/leads",
        json={"source": "website", "contact_id": cid, "interest_project_id": project["id"]},
    )
    assert again.status_code == 409
    assert again.json()["code"] == "OPEN_LEAD_EXISTS"
    assert again.json()["lead_id"] == first["id"]
    # Another project (or none) is a separate inquiry.
    await crm.lead(admin, contact_id=cid)


async def test_routing_round_robin_and_queue(crm: Api, admin: User, teams: dict[str, Any]) -> None:
    await _route(crm, admin, teams["t1"])
    owners = []
    for i in range(3):
        lead = await crm.lead(
            teams["director"],
            contact={"full_name_ar": f"عميل {i}", "phones": [{"phone": f"0100000000{i}"}]},
        )
        owners.append(lead["assigned_to"]["id"])
    # Turns alternate between the team's two agents (order: joined first, then id).
    assert set(owners) == {str(teams["a1"].id), str(teams["a2"].id)}
    assert owners[0] != owners[1]
    assert owners[2] == owners[0]

    await _route(crm, admin, teams["t1"], auto=False)
    queued = await crm.lead(
        teams["director"],
        contact={"full_name_ar": "في الانتظار", "phones": [{"phone": "01000000009"}]},
    )
    assert queued["assigned_to"] is None
    assert queued["team"]["id"] == str(teams["t1"].id)

    m1_queue = await crm.ok(teams["m1"], "GET", "/leads", params={"unassigned": True})
    assert [i["id"] for i in m1_queue["items"]] == [queued["id"]]
    m2_queue = await crm.ok(teams["m2"], "GET", "/leads", params={"unassigned": True})
    assert m2_queue["total"] == 0
    first_agent = teams["a1"] if owners[0] == str(teams["a1"].id) else teams["a2"]
    other_agent = teams["a2"] if first_agent is teams["a1"] else teams["a1"]
    mine = await crm.ok(first_agent, "GET", "/leads")
    assert mine["total"] == 2
    hidden = await crm.call(other_agent, "GET", f"/leads/{mine['items'][0]['id']}")
    assert hidden.status_code == 404


async def test_manager_routes_to_own_team(crm: Api, admin: User, teams: dict[str, Any]) -> None:
    await _route(crm, admin, teams["t1"])  # the default team is t1 …
    lead = await crm.lead(teams["m2"])  # … but a manager's leads stay in their team
    assert lead["team"]["id"] == str(teams["t2"].id)
    assert lead["assigned_to"]["id"] == str(teams["b1"].id)


async def test_assignment_rules(crm: Api, admin: User, teams: dict[str, Any]) -> None:
    await _route(crm, admin, teams["t1"], auto=False)
    lead = await crm.lead(teams["m1"])
    assert lead["assigned_to"] is None

    options = await crm.ok(teams["m1"], "GET", "/leads/assignees")
    assert {o["full_name_ar"] for o in options} == {"مدير 1", "وكيل 1", "وكيل 2"}
    outside = await crm.call(
        teams["m1"],
        "POST",
        f"/leads/{lead['id']}/assign",
        json={"version": lead["version"], "assigned_to_id": str(teams["b1"].id)},
    )
    assert outside.json()["code"] == "ASSIGNEE_INVALID"
    viewer = await crm.call(
        teams["m1"],
        "POST",
        f"/leads/{lead['id']}/assign",
        json={"version": lead["version"], "assigned_to_id": str(teams["viewer"].id)},
    )
    assert viewer.json()["code"] == "ASSIGNEE_INVALID"
    done = await crm.ok(
        teams["m1"],
        "POST",
        f"/leads/{lead['id']}/assign",
        json={"version": lead["version"], "assigned_to_id": str(teams["a2"].id)},
    )
    assert done["assigned_to"]["id"] == str(teams["a2"].id)
    assert done["assigned_at"]
    # The director can move it across teams; the team follows the assignee.
    moved = await crm.ok(
        teams["director"],
        "POST",
        f"/leads/{lead['id']}/assign",
        json={"version": done["version"], "assigned_to_id": str(teams["b1"].id)},
    )
    assert moved["team"]["id"] == str(teams["t2"].id)
    agent = await crm.call(
        teams["a1"],
        "POST",
        f"/leads/{lead['id']}/assign",
        json={"version": moved["version"], "assigned_to_id": None},
    )
    assert agent.status_code == 403


async def test_update_rescores_and_filters(crm: Api, admin: User) -> None:
    project = await _project(crm, admin)
    lead = await crm.lead(admin, source="facebook_ads")
    assert lead["score"] == 5
    updated = await crm.ok(
        admin,
        "PATCH",
        f"/leads/{lead['id']}",
        json={
            "version": lead["version"],
            "interest_project_id": project["id"],
            "budget_max": "1500000",
            "interest_unit_types": ["apartment", "apartment"],
        },
    )
    assert updated["score"] == 5 + 15 + 10 + 5
    assert updated["interest_unit_types"] == ["apartment"]
    bad = await crm.call(
        admin,
        "PATCH",
        f"/leads/{lead['id']}",
        json={"version": updated["version"], "budget_min": "2000000"},
    )
    assert bad.status_code == 422
    hot = await crm.ok(admin, "GET", "/leads", params={"temperature": ["hot"]})
    warm = await crm.ok(
        admin, "GET", "/leads", params={"temperature": ["cold", "warm"], "q": "محمد"}
    )
    assert (hot["total"], warm["total"]) == (0, 1)
    by_stage = await crm.ok(
        admin, "GET", "/leads", params={"stage": ["new"], "source": ["facebook_ads"]}
    )
    assert by_stage["items"][0]["primary_phone"] == "+201012345678"
    viewer_list = await crm.ok(admin, "GET", "/leads", params={"sort": "-score"})
    assert viewer_list["total"] == 1


async def test_viewer_reads_but_cannot_write(crm: Api, admin: User, teams: dict[str, Any]) -> None:
    lead = await crm.lead(admin)
    await crm.ok(teams["viewer"], "GET", f"/leads/{lead['id']}")
    await crm.ok(teams["viewer"], "GET", f"/contacts/{lead['contact']['id']}")
    denied = await crm.call(
        teams["viewer"],
        "POST",
        "/contacts",
        json={"full_name_ar": "س", "phones": [{"phone": PHONE_B}]},
    )
    assert denied.status_code == 403


# ---------------- public capture ----------------


async def _client(crm: Api, admin: User, **kw: Any) -> Any:
    return await crm.ok(admin, "POST", "/api-clients", 201, json={"name": "الموقع", **kw})


async def _capture(crm: Api, key: str | None, body: dict[str, Any], **headers: str) -> Response:
    hdrs = {"X-API-Key": key} if key else {}
    return await crm.call(None, "POST", "/public/leads", json=body, headers={**hdrs, **headers})


async def test_capture_creates_routes_dedupes_and_reinquires(
    crm: Api, admin: User, teams: dict[str, Any], db_session: AsyncSession
) -> None:
    project = await _project(crm, admin, "ESH-D7")
    await _route(crm, admin, teams["t1"])
    created = await _client(crm, admin)
    key = created["api_key"]
    body = {
        "name": "سارة محمود",
        "phone": "01223334444",
        "email": "sara@example.com",
        "project_code": "esh-d7",
        "budget_max": 1800000,
        "external_ref": "form-1",
        "message": "عايزة شقة",
        "utm": {"source": "facebook", "campaign": "d7"},
    }
    first = await _capture(crm, key, body)
    assert (first.status_code, first.json()["status"]) == (201, "created")
    lead_id = first.json()["reference"]
    lead = await crm.ok(admin, "GET", f"/leads/{lead_id}")
    assert lead["source"] == "website"
    assert lead["api_client_name"] == "الموقع"
    assert lead["project"]["id"] == project["id"]
    assert lead["assigned_to"]["id"] in {str(teams["a1"].id), str(teams["a2"].id)}
    assert lead["contact"]["full_name_ar"] == "سارة محمود"
    assert lead["source_meta"]["inquiries"][0]["utm"] == {"source": "facebook", "campaign": "d7"}

    dup = await _capture(crm, key, body)
    assert (dup.status_code, dup.json()) == (200, {"reference": lead_id, "status": "duplicate"})

    again = await _capture(
        crm,
        key,
        {**body, "external_ref": "form-2", "phone": "+20 122 333 4444", "source": "whatsapp"},
    )
    assert (again.status_code, again.json()["status"]) == (200, "reinquiry")
    after = await crm.ok(admin, "GET", f"/leads/{lead_id}")
    assert after["inquiry_count"] == 2
    assert after["score"] == lead["score"] + 10
    assert [i["source"] for i in after["source_meta"]["inquiries"]] == ["website", "whatsapp"]
    contacts = await crm.ok(admin, "GET", "/contacts")
    assert contacts["total"] == 1

    other_project = await _capture(
        crm, key, {"name": "سارة محمود", "phone": "01223334444", "project_code": "NOPE"}
    )
    assert other_project.json()["status"] == "created"
    new_lead = await crm.ok(admin, "GET", f"/leads/{other_project.json()['reference']}")
    assert new_lead["source_meta"]["inquiries"][0]["unknown_project_code"] == "NOPE"

    client_row = await db_session.execute(
        text("SELECT last_used_at FROM api_clients WHERE id = :i"), {"i": created["client"]["id"]}
    )
    assert client_row.scalar() is not None


async def test_capture_on_shared_number_flags_review(crm: Api, admin: User) -> None:
    await crm.contact(admin, phone=LANDLINE, full_name_ar="جمال")
    await crm.ok(
        admin,
        "POST",
        "/contacts",
        201,
        json={
            "full_name_ar": "سهير",
            "phones": [{"phone": LANDLINE}],
            "share_reason": "تليفون المنزل",
        },
    )
    key = (await _client(crm, admin, default_source="whatsapp"))["api_key"]
    result = await _capture(crm, key, {"name": "Sameh", "phone": LANDLINE})
    assert result.json()["status"] == "created"
    lead = await crm.ok(admin, "GET", f"/leads/{result.json()['reference']}")
    assert lead["source"] == "whatsapp"
    assert lead["contact"]["full_name_en"] == "Sameh"
    assert lead["contact"]["needs_review"] is True
    assert [p["kind"] for p in lead["contact"]["phones"]] == ["landline"]  # not "whatsapp"
    review = await crm.ok(admin, "GET", "/contacts", params={"needs_review": True})
    assert review["total"] == 1

    # Resolving it: fold the web-form record into the right person; the flag goes with it.
    gamal = (await crm.ok(admin, "GET", "/contacts", params={"q": "جمال"}))["items"][0]
    target = await crm.ok(admin, "GET", f"/contacts/{gamal['id']}")
    merged = await crm.ok(
        admin,
        "POST",
        f"/contacts/{gamal['id']}/merge",
        json={
            "source_contact_id": lead["contact"]["id"],
            "source_version": lead["contact"]["version"],
            "target_version": target["version"],
        },
    )
    assert merged["contact"]["needs_review"] is False
    assert merged["moved"]["leads"] == 1


async def test_capture_authentication(crm: Api, admin: User) -> None:
    body = {"name": "Ali", "phone": PHONE_A}
    assert (await _capture(crm, None, body)).json()["code"] == "API_KEY_INVALID"
    assert (await _capture(crm, "esk_deadbeef_nope", body)).status_code == 401
    created = await _client(crm, admin)
    key, client_id = created["api_key"], created["client"]["id"]
    assert (await _capture(crm, key[:-1] + "x", body)).status_code == 401
    listed = await crm.ok(admin, "GET", "/api-clients")
    assert [c["key_prefix"] for c in listed] == [created["client"]["key_prefix"]]
    assert "key_hash" not in listed[0]
    await crm.ok(admin, "POST", f"/api-clients/{client_id}/revoke")
    assert (await _capture(crm, key, body)).status_code == 401
    await crm.ok(admin, "DELETE", f"/api-clients/{client_id}", 204)
    assert await crm.ok(admin, "GET", "/api-clients") == []


async def test_signed_client_needs_a_valid_signature(crm: Api, admin: User) -> None:
    created = await _client(crm, admin, signed=True)
    key, secret = created["api_key"], created["hmac_secret"]
    assert created["client"]["signed"] is True
    assert secret
    raw = json.dumps({"name": "Ali", "phone": PHONE_A}).encode()
    unsigned = await crm.call(
        None,
        "POST",
        "/public/leads",
        content=raw,
        headers={"X-API-Key": key, "Content-Type": "application/json"},
    )
    assert unsigned.json()["code"] == "SIGNATURE_INVALID"
    ts = str(int(time.time()))
    signed = await crm.call(
        None,
        "POST",
        "/public/leads",
        content=raw,
        headers={
            "X-API-Key": key,
            "Content-Type": "application/json",
            "X-Eshbelia-Timestamp": ts,
            "X-Eshbelia-Signature": sign(secret, ts, raw),
        },
    )
    assert signed.status_code == 201, signed.text


async def test_api_clients_are_admin_only(crm: Api, teams: dict[str, Any]) -> None:
    for who in ("director", "m1", "viewer"):
        resp = await crm.call(teams[who], "GET", "/api-clients")
        assert resp.status_code == 403, who


async def test_audit_trail_for_contacts_and_leads(
    crm: Api, admin: User, db_session: AsyncSession
) -> None:
    lead = await crm.lead(admin)
    rows = (
        await db_session.scalars(
            select(AuditLog.entity_type).where(AuditLog.action == "create").order_by(AuditLog.id)
        )
    ).all()
    assert {"contacts", "contact_phones", "leads"} <= set(rows)
    updates = await db_session.scalar(
        select(AuditLog).where(
            AuditLog.entity_type == "leads",
            AuditLog.entity_id == uuid.UUID(lead["id"]),
            AuditLog.action == "update",
        )
    )
    assert updates is None  # scored before the insert: no second row


async def test_demo_seed_creates_contacts_and_leads(db_session: AsyncSession) -> None:
    from scripts.seed import seed_staff  # noqa: PLC0415
    from scripts.seed_inventory import seed_inventory  # noqa: PLC0415
    from scripts.seed_leads import seed_leads  # noqa: PLC0415

    await seed_staff(db_session, "Seed-Passw0rd-123")
    admin_id = await db_session.scalar(select(User.id).where(User.role == Role.ADMIN))
    await seed_inventory(db_session, admin_id)
    await seed_leads(db_session)
    await seed_leads(db_session)  # idempotent
    rows = (
        await db_session.execute(
            text("SELECT count(*), count(DISTINCT contact_id), sum(inquiry_count) FROM leads")
        )
    ).one()
    assert tuple(rows) == (29, 29, 30)
    shared = await db_session.scalar(
        select(ContactPhone.is_shared).where(ContactPhone.phone_e164 == "+20482601234").limit(1)
    )
    review = await db_session.scalar(text("SELECT count(*) FROM contacts WHERE needs_review"))
    unassigned = await db_session.scalar(
        text("SELECT count(*) FROM leads WHERE assigned_to_id IS NULL")
    )
    assert (shared, review, unassigned) == (True, 1, 0)
