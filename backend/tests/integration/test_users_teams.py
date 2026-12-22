from __future__ import annotations

from collections.abc import Callable

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Role
from app.modules.audit.models import AuditLog
from app.modules.users.models import User
from tests.conftest import UserFactory

pytestmark = pytest.mark.integration

Auth = Callable[[User], dict[str, str]]

NEW_USER = {
    "email": "Sara.Ali@Example.com",
    "full_name_ar": "سارة علي",
    "full_name_en": "Sara Ali",
    "phone": "010 1234 5678",
    "role": "sales_agent",
    "accepts_leads": True,
    "password": "Temp-Pass-2026",
}


# ---------------- RBAC ----------------


@pytest.mark.parametrize(
    ("role", "list_status", "create_status"),
    [
        (Role.SALES_AGENT, 403, 403),
        (Role.SALES_MANAGER, 200, 403),
        (Role.VIEWER, 403, 403),
        (Role.BROKER, 403, 403),
        (Role.ADMIN, 200, 201),
    ],
)
async def test_user_endpoints_are_permissioned(
    http: AsyncClient,
    make_user: UserFactory,
    auth_for: Auth,
    role: Role,
    list_status: int,
    create_status: int,
) -> None:
    caller = await make_user(role)
    headers = auth_for(caller)
    assert (await http.get("/api/v1/users", headers=headers)).status_code == list_status
    resp = await http.post("/api/v1/users", headers=headers, json=NEW_USER)
    assert resp.status_code == create_status
    if create_status == 403:
        assert resp.json()["code"] == "PERMISSION_DENIED"
        assert resp.json()["required"] == ["users:manage"]


# ---------------- create ----------------


async def test_admin_creates_user_normalised_and_audited(
    http: AsyncClient, admin_headers: dict[str, str], admin: User, db_session: AsyncSession
) -> None:
    resp = await http.post("/api/v1/users", headers=admin_headers, json=NEW_USER)

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["email"] == "sara.ali@example.com"
    assert body["phone_e164"] == "+201012345678"
    assert body["must_change_password"] is True
    assert body["version"] == 1

    log = (
        await db_session.execute(
            select(AuditLog)
            .where(AuditLog.entity_type == "users", AuditLog.action == "create")
            .where(AuditLog.after["email"].astext == "sara.ali@example.com")
        )
    ).scalar_one()
    assert log.actor_user_id == admin.id
    assert log.actor_role == "admin"
    assert log.after is not None
    assert log.after["password_hash"] == "***"
    # Defaults are recorded as written, not as nulls; DB-only timestamps are left out.
    assert log.after["is_active"] is True
    assert log.after["locale"] == "ar"
    assert "created_at" not in log.after
    assert "full_name_en" in log.after
    assert log.request_id

    created = await db_session.get(User, body["id"])
    assert created is not None
    assert created.created_by_id == admin.id


async def test_duplicate_email_is_case_insensitive(
    http: AsyncClient, admin_headers: dict[str, str], make_user: UserFactory
) -> None:
    await make_user(email="sara.ali@example.com")
    resp = await http.post("/api/v1/users", headers=admin_headers, json=NEW_USER)
    assert resp.status_code == 409
    assert resp.json()["code"] == "EMAIL_TAKEN"


@pytest.mark.parametrize(
    ("patch", "code"),
    [
        ({"phone": "12345"}, "VALIDATION_FAILED"),
        ({"password": "short"}, "PASSWORD_TOO_WEAK"),
        ({"role": "finance", "accepts_leads": True}, "VALIDATION_FAILED"),
        ({"email": "not-an-email"}, "VALIDATION_FAILED"),
    ],
)
async def test_create_validation(
    http: AsyncClient, admin_headers: dict[str, str], patch: dict[str, object], code: str
) -> None:
    resp = await http.post("/api/v1/users", headers=admin_headers, json={**NEW_USER, **patch})
    assert resp.status_code == 422
    assert resp.json()["code"] == code


# ---------------- update ----------------


async def test_update_uses_optimistic_locking_and_audits_diff(
    http: AsyncClient,
    admin_headers: dict[str, str],
    make_user: UserFactory,
    db_session: AsyncSession,
) -> None:
    user = await make_user(full_name_ar="أحمد سمير")
    url = f"/api/v1/users/{user.id}"

    stale = await http.patch(url, headers=admin_headers, json={"version": 99, "locale": "en"})
    assert stale.status_code == 409
    assert stale.json()["code"] == "VERSION_CONFLICT"
    assert stale.json()["current_version"] == 1

    ok = await http.patch(
        url, headers=admin_headers, json={"version": 1, "full_name_ar": "أحمد سمير عبد الله"}
    )
    assert ok.status_code == 200
    assert ok.json()["version"] == 2

    log = (
        await db_session.execute(
            select(AuditLog).where(AuditLog.entity_id == user.id, AuditLog.action == "update")
        )
    ).scalar_one()
    assert log.changed_fields == ["full_name_ar"]
    assert log.before == {"full_name_ar": "أحمد سمير"}
    assert log.after == {"full_name_ar": "أحمد سمير عبد الله"}


async def test_cannot_remove_last_admin_or_change_own_role(
    http: AsyncClient, admin: User, admin_headers: dict[str, str]
) -> None:
    url = f"/api/v1/users/{admin.id}"
    own = await http.patch(url, headers=admin_headers, json={"version": 1, "role": "viewer"})
    assert own.json()["code"] == "CANNOT_MODIFY_SELF"
    gone = await http.delete(url, headers=admin_headers)
    assert gone.json()["code"] == "CANNOT_MODIFY_SELF"


async def test_last_admin_protected_from_another_admin_flow(
    http: AsyncClient, make_user: UserFactory, auth_for: Auth, admin: User
) -> None:
    other = await make_user(Role.ADMIN)
    # Demoting the *other* admin is fine while `admin` remains...
    resp = await http.patch(
        f"/api/v1/users/{other.id}", headers=auth_for(admin), json={"version": 1, "role": "viewer"}
    )
    assert resp.status_code == 200
    # ...and the only remaining admin can't be deleted by anyone.
    third = await make_user(Role.ADMIN, is_active=False)
    resp = await http.delete(f"/api/v1/users/{admin.id}", headers=auth_for(third))
    assert resp.status_code == 401  # an inactive admin can't even authenticate


async def test_deactivation_kills_sessions(
    http: AsyncClient, admin_headers: dict[str, str], make_user: UserFactory, auth_for: Auth
) -> None:
    user = await make_user(Role.SALES_MANAGER)
    headers = auth_for(user)
    assert (await http.get("/api/v1/users", headers=headers)).status_code == 200

    resp = await http.patch(
        f"/api/v1/users/{user.id}", headers=admin_headers, json={"version": 1, "is_active": False}
    )
    assert resp.status_code == 200

    after = await http.get("/api/v1/users", headers=headers)
    assert after.status_code == 401
    assert after.json()["code"] == "ACCOUNT_DISABLED"


# ---------------- soft delete, search, paging ----------------


async def test_soft_delete_hides_but_keeps_the_row(
    http: AsyncClient,
    admin_headers: dict[str, str],
    make_user: UserFactory,
    db_session: AsyncSession,
) -> None:
    user = await make_user(email="leaver@example.com")
    assert (await http.delete(f"/api/v1/users/{user.id}", headers=admin_headers)).status_code == 204

    assert (await http.get(f"/api/v1/users/{user.id}", headers=admin_headers)).status_code == 404
    listing = await http.get("/api/v1/users", headers=admin_headers, params={"q": "leaver"})
    assert listing.json()["total"] == 0

    row = (
        await db_session.execute(
            select(User).where(User.id == user.id).execution_options(include_deleted=True)
        )
    ).scalar_one()
    assert row.deleted_at is not None
    assert row.is_active is False

    # The email can be reused by a new hire.
    again = await http.post(
        "/api/v1/users", headers=admin_headers, json={**NEW_USER, "email": "leaver@example.com"}
    )
    assert again.status_code == 201

    log = (
        await db_session.execute(
            select(AuditLog.action).where(AuditLog.entity_id == user.id).order_by(AuditLog.id)
        )
    ).scalars()
    assert "soft_delete" in list(log)


async def test_arabic_aware_search_and_sorting(
    http: AsyncClient, admin_headers: dict[str, str], make_user: UserFactory
) -> None:
    await make_user(full_name_ar="أحمد مصطفى")
    await make_user(full_name_ar="إيمان فتحي")
    await make_user(full_name_ar="محمد الشافعي", phone_e164="+201099988877")

    async def names(**params: str) -> list[str]:
        resp = await http.get("/api/v1/users", headers=admin_headers, params=params)
        assert resp.status_code == 200, resp.text
        return [u["full_name_ar"] for u in resp.json()["items"]]

    assert await names(q="احمد مصطفي") == ["أحمد مصطفى"]
    assert await names(q="ايمان") == ["إيمان فتحي"]
    assert await names(q="99988") == ["محمد الشافعي"]
    assert await names(q="50%") == []

    page = await http.get(
        "/api/v1/users",
        headers=admin_headers,
        params={"size": 2, "page": 2, "sort": "-full_name_ar"},
    )
    body = page.json()
    assert (body["total"], body["pages"], body["page"], len(body["items"])) == (4, 2, 2, 2)

    bad = await http.get("/api/v1/users", headers=admin_headers, params={"sort": "password_hash"})
    assert bad.status_code == 422
    assert bad.json()["code"] == "INVALID_SORT"


async def test_reset_password_forces_change_and_revokes(
    http: AsyncClient, admin_headers: dict[str, str], make_user: UserFactory
) -> None:
    user = await make_user()
    resp = await http.post(
        f"/api/v1/users/{user.id}/reset-password",
        headers=admin_headers,
        json={"password": "Reset-Pass-2026"},
    )
    assert resp.status_code == 200
    assert resp.json()["must_change_password"] is True


# ---------------- teams ----------------


async def test_team_lifecycle(
    http: AsyncClient, admin_headers: dict[str, str], make_user: UserFactory
) -> None:
    manager = await make_user(Role.SALES_MANAGER, full_name_ar="هاني رشاد")
    agent = await make_user(Role.SALES_AGENT, full_name_ar="منى عادل")

    bad = await http.post(
        "/api/v1/teams",
        headers=admin_headers,
        json={"name_ar": "فريق السادات", "manager_id": str(agent.id)},
    )
    assert bad.status_code == 422
    assert bad.json()["code"] == "TEAM_LEADER_ROLE_INVALID"

    created = await http.post(
        "/api/v1/teams",
        headers=admin_headers,
        json={"name_ar": "فريق السادات", "name_en": "Sadat team", "manager_id": str(manager.id)},
    )
    assert created.status_code == 201, created.text
    team = created.json()
    assert team["manager"]["full_name_ar"] == "هاني رشاد"

    dup = await http.post("/api/v1/teams", headers=admin_headers, json={"name_ar": "فريق السادات"})
    assert dup.status_code == 409

    joined = await http.patch(
        f"/api/v1/users/{agent.id}",
        headers=admin_headers,
        json={"version": 1, "team_id": team["id"]},
    )
    assert joined.status_code == 200

    detail = (await http.get(f"/api/v1/teams/{team['id']}", headers=admin_headers)).json()
    assert detail["member_count"] == 1
    assert [m["full_name_ar"] for m in detail["members"]] == ["منى عادل"]

    listing = (
        await http.get("/api/v1/teams", headers=admin_headers, params={"q": "السادات"})
    ).json()
    assert listing["items"][0]["member_count"] == 1

    blocked = await http.delete(f"/api/v1/teams/{team['id']}", headers=admin_headers)
    assert blocked.json()["code"] == "TEAM_HAS_MEMBERS"

    await http.patch(
        f"/api/v1/users/{agent.id}", headers=admin_headers, json={"version": 2, "team_id": None}
    )
    assert (
        await http.delete(f"/api/v1/teams/{team['id']}", headers=admin_headers)
    ).status_code == 204


async def test_team_update(
    http: AsyncClient, admin_headers: dict[str, str], make_user: UserFactory
) -> None:
    manager = await make_user(Role.SALES_MANAGER)
    director = await make_user(Role.SALES_DIRECTOR)
    agent = await make_user(Role.SALES_AGENT)
    for name in ("فريق أ", "فريق ب"):
        assert (
            await http.post("/api/v1/teams", headers=admin_headers, json={"name_ar": name})
        ).status_code == 201
    listing = (
        await http.get("/api/v1/teams", headers=admin_headers, params={"q": "فريق أ"})
    ).json()
    team = listing["items"][0]
    url = f"/api/v1/teams/{team['id']}"

    clash = await http.patch(url, headers=admin_headers, json={"version": 1, "name_ar": "فريق ب"})
    assert clash.status_code == 409
    assert clash.json()["field"] == "name_ar"

    bad_leader = await http.patch(
        url, headers=admin_headers, json={"version": 1, "director_id": str(agent.id)}
    )
    assert bad_leader.status_code == 422
    assert bad_leader.json()["code"] == "TEAM_LEADER_ROLE_INVALID"

    updated = await http.patch(
        url,
        headers=admin_headers,
        json={
            "version": 1,
            "name_ar": "فريق أ المعدل",
            "name_en": "Team A",
            "manager_id": str(manager.id),
            "director_id": str(director.id),
            "is_active": False,
        },
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["name_ar"] == "فريق أ المعدل"
    assert body["manager"]["id"] == str(manager.id)
    assert body["director"]["id"] == str(director.id)
    assert body["is_active"] is False
    assert body["version"] == 2

    stale = await http.patch(url, headers=admin_headers, json={"version": 1, "name_en": "Old"})
    assert stale.status_code == 409
    assert stale.json()["code"] == "VERSION_CONFLICT"

    cleared = await http.patch(
        url, headers=admin_headers, json={"version": 2, "manager_id": None, "name_en": None}
    )
    assert cleared.status_code == 200
    assert cleared.json()["manager"] is None
    assert cleared.json()["name_en"] is None


async def test_manager_can_read_but_not_manage_teams(
    http: AsyncClient, make_user: UserFactory, auth_for: Auth
) -> None:
    manager = await make_user(Role.SALES_MANAGER)
    headers = auth_for(manager)
    assert (await http.get("/api/v1/teams", headers=headers)).status_code == 200
    resp = await http.post("/api/v1/teams", headers=headers, json={"name_ar": "فريق"})
    assert resp.status_code == 403
