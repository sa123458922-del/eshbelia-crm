from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Role
from app.modules.audit.models import AuditLog
from app.modules.auth import service as auth_service
from app.modules.auth.models import RefreshToken
from app.modules.auth.router import REFRESH_COOKIE
from app.modules.users.models import User
from tests.conftest import TEST_PASSWORD, UserFactory

pytestmark = pytest.mark.integration

CSRF = {"X-Requested-With": "eshbelia"}


async def login(http: AsyncClient, email: str, password: str = TEST_PASSWORD) -> dict[str, object]:
    resp = await http.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()  # type: ignore[no-any-return]


async def refresh(http: AsyncClient, token: str | None = None) -> int:
    if token:
        http.cookies.clear()
        http.cookies.set(REFRESH_COOKIE, token, path="/api/v1/auth")
    resp = await http.post("/api/v1/auth/refresh", headers=CSRF)
    return resp.status_code


async def test_login_returns_token_cookie_and_profile(
    http: AsyncClient, make_user: UserFactory, db_session: AsyncSession
) -> None:
    user = await make_user(Role.SALES_MANAGER, email="manager@example.com")

    resp = await http.post(
        "/api/v1/auth/login", json={"email": "Manager@Example.com", "password": TEST_PASSWORD}
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["token_type"] == "bearer"
    assert 0 < body["expires_in"] <= 15 * 60
    assert body["user"]["role"] == "sales_manager"
    assert body["user"]["data_scope"] == "team"
    assert "users:read" in body["user"]["permissions"]
    assert "users:manage" not in body["user"]["permissions"]
    cookie = resp.headers["set-cookie"]
    assert f"{REFRESH_COOKIE}=" in cookie
    assert "HttpOnly" in cookie
    assert "Path=/api/v1/auth" in cookie
    assert "SameSite=strict" in cookie
    assert resp.headers["cache-control"] == "no-store"

    me = await http.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"}
    )
    assert me.status_code == 200
    assert me.json()["email"] == "manager@example.com"

    events = (
        await db_session.execute(select(AuditLog.action).where(AuditLog.entity_id == user.id))
    ).scalars()
    assert "login" in set(events)
    await db_session.refresh(user)
    assert user.last_login_at is not None


async def test_wrong_password_is_generic_and_audited(
    http: AsyncClient, make_user: UserFactory, db_session: AsyncSession
) -> None:
    user = await make_user(email="agent@example.com")
    for email in ("agent@example.com", "nobody@example.com"):
        resp = await http.post(
            "/api/v1/auth/login", json={"email": email, "password": "Wrong-pass-123"}
        )
        assert resp.status_code == 401
        assert resp.json()["code"] == "INVALID_CREDENTIALS"

    failed = (
        await db_session.execute(
            select(AuditLog).where(AuditLog.action == "login_failed").order_by(AuditLog.id)
        )
    ).scalars()
    rows = list(failed)
    assert [r.entity_id for r in rows] == [user.id, None]


async def test_failed_attempts_lock_the_email_for_a_while(
    http: AsyncClient, make_user: UserFactory
) -> None:
    await make_user(email="target@example.com")
    for _ in range(auth_service.LOGIN_FAILURES_PER_EMAIL):
        await http.post(
            "/api/v1/auth/login", json={"email": "target@example.com", "password": "nope-12345"}
        )

    resp = await http.post(
        "/api/v1/auth/login", json={"email": "target@example.com", "password": TEST_PASSWORD}
    )
    assert resp.status_code == 429
    assert resp.json()["code"] == "RATE_LIMITED"
    assert int(resp.headers["retry-after"]) > 0


async def test_disabled_account_cannot_sign_in(http: AsyncClient, make_user: UserFactory) -> None:
    await make_user(email="gone@example.com", is_active=False)
    resp = await http.post(
        "/api/v1/auth/login", json={"email": "gone@example.com", "password": TEST_PASSWORD}
    )
    assert resp.status_code == 401
    assert resp.json()["code"] == "ACCOUNT_DISABLED"


async def test_refresh_requires_csrf_header(http: AsyncClient, make_user: UserFactory) -> None:
    await make_user(email="a@example.com")
    await login(http, "a@example.com")
    resp = await http.post("/api/v1/auth/refresh")
    assert resp.status_code == 403
    assert resp.json()["code"] == "CSRF_HEADER_MISSING"


async def test_refresh_rotates_and_detects_reuse(
    http: AsyncClient,
    make_user: UserFactory,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(auth_service, "ROTATION_GRACE", timedelta(0))
    await make_user(email="b@example.com")
    await login(http, "b@example.com")
    first = http.cookies[REFRESH_COOKIE]

    assert await refresh(http) == 200
    second = http.cookies[REFRESH_COOKIE]
    assert second != first

    # An attacker replays the stolen, already-rotated token...
    assert await refresh(http, first) == 401
    # ...which revokes the whole family, so the legitimate holder is signed out too.
    assert await refresh(http, second) == 401
    tokens = list((await db_session.execute(select(RefreshToken))).scalars())
    assert all(t.revoked_at is not None for t in tokens)
    assert {t.revoked_reason for t in tokens} >= {"reuse_detected"}


async def test_parallel_refresh_within_grace_is_not_theft(
    http: AsyncClient, make_user: UserFactory
) -> None:
    await make_user(email="tabs@example.com")
    await login(http, "tabs@example.com")
    original = http.cookies[REFRESH_COOKIE]

    assert await refresh(http) == 200
    # A second tab still holding the original cookie refreshes moments later.
    assert await refresh(http, original) == 200


async def test_logout_revokes_the_session(http: AsyncClient, make_user: UserFactory) -> None:
    await make_user(email="c@example.com")
    await login(http, "c@example.com")
    token = http.cookies[REFRESH_COOKIE]

    resp = await http.post("/api/v1/auth/logout", headers=CSRF)
    assert resp.status_code == 204
    assert await refresh(http, token) == 401


async def test_temporary_password_must_be_changed_first(
    http: AsyncClient, make_user: UserFactory, auth_for: Callable[[User], dict[str, str]]
) -> None:
    user = await make_user(Role.SALES_MANAGER, email="new@example.com", must_change_password=True)
    headers = auth_for(user)

    blocked = await http.get("/api/v1/users", headers=headers)
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "PASSWORD_CHANGE_REQUIRED"
    assert (await http.get("/api/v1/auth/me", headers=headers)).status_code == 200

    wrong = await http.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"current_password": "not-it-123", "new_password": "Brand-New-2026"},
    )
    assert wrong.json()["code"] == "PASSWORD_INCORRECT"
    weak = await http.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"current_password": TEST_PASSWORD, "new_password": "short"},
    )
    assert weak.json()["code"] == "PASSWORD_TOO_WEAK"

    ok = await http.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"current_password": TEST_PASSWORD, "new_password": "Brand-New-2026"},
    )
    assert ok.status_code == 200
    assert ok.json()["user"]["must_change_password"] is False
    fresh = {"Authorization": f"Bearer {ok.json()['access_token']}"}
    assert (await http.get("/api/v1/users", headers=fresh)).status_code == 200
    await login(http, "new@example.com", "Brand-New-2026")


@pytest.mark.parametrize(
    ("header", "code"),
    [
        (None, "UNAUTHENTICATED"),
        ("Bearer not-a-jwt", "TOKEN_INVALID"),
        ("Basic Zm9vOmJhcg==", "UNAUTHENTICATED"),
    ],
)
async def test_bad_credentials_rejected(http: AsyncClient, header: str | None, code: str) -> None:
    headers = {"Authorization": header} if header else {}
    resp = await http.get("/api/v1/auth/me", headers=headers)
    assert resp.status_code == 401
    assert resp.json()["code"] == code


async def test_profile_update(
    http: AsyncClient, make_user: UserFactory, auth_for: Callable[[User], dict[str, str]]
) -> None:
    user = await make_user(email="p@example.com")
    resp = await http.patch(
        "/api/v1/auth/me",
        headers=auth_for(user),
        json={"full_name_en": "Mona Adel", "phone": "٠١٠١٢٣٤٥٦٧٨", "locale": "en"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert (body["full_name_en"], body["phone_e164"], body["locale"]) == (
        "Mona Adel",
        "+201012345678",
        "en",
    )


async def test_global_rate_limit_headers(http: AsyncClient) -> None:
    resp = await http.get("/api/v1/meta")
    assert resp.headers["x-ratelimit-limit"] == "120"
    assert int(resp.headers["x-ratelimit-remaining"]) == 119
