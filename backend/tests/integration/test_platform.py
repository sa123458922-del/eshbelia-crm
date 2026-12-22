"""Settings, audit log API, append-only guarantee, and SQL/Python normalisation parity."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.arabic import ar_normalize
from app.core.permissions import Role
from app.modules.users.models import User
from tests.conftest import UserFactory

pytestmark = pytest.mark.integration

Auth = Callable[[User], dict[str, str]]


# ---------------- settings ----------------


async def test_settings_defaults_and_typed_updates(
    http: AsyncClient, admin_headers: dict[str, str]
) -> None:
    listing = await http.get("/api/v1/settings", headers=admin_headers)
    assert listing.status_code == 200
    by_key = {s["key"]: s for s in listing.json()}
    assert by_key["discount_limits"]["is_default"] is True
    assert by_key["discount_limits"]["value"]["sales_agent"] == "2"
    assert by_key["hold_duration_minutes"]["value"] == 2880

    ok = await http.put(
        "/api/v1/settings/discount_limits",
        headers=admin_headers,
        json={"value": {"sales_agent": 3, "sales_manager": 6}, "reason": "Q1 campaign"},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["value"]["sales_agent"] == "3"
    assert ok.json()["value"]["sales_director"] == "10"  # untouched keys keep defaults
    assert ok.json()["is_default"] is False

    bad = await http.put(
        "/api/v1/settings/discount_limits",
        headers=admin_headers,
        json={"value": {"sales_agent": 150}},
    )
    assert bad.status_code == 422
    assert bad.json()["code"] == "SETTING_INVALID"
    assert bad.json()["errors"][0]["field"] == "value.sales_agent"

    unknown = await http.put("/api/v1/settings/nope", headers=admin_headers, json={"value": 1})
    assert unknown.status_code == 404
    assert unknown.json()["code"] == "SETTING_UNKNOWN"


async def test_finance_reads_settings_but_cannot_change_them(
    http: AsyncClient, make_user: UserFactory, auth_for: Auth
) -> None:
    finance = auth_for(await make_user(Role.FINANCE))
    assert (await http.get("/api/v1/settings", headers=finance)).status_code == 200
    resp = await http.put("/api/v1/settings/overdue_grace_days", headers=finance, json={"value": 3})
    assert resp.status_code == 403


# ---------------- audit API ----------------


async def test_audit_log_api(
    http: AsyncClient,
    admin: User,
    admin_headers: dict[str, str],
    make_user: UserFactory,
    auth_for: Auth,
) -> None:
    await http.put(
        "/api/v1/settings/overdue_grace_days",
        headers=admin_headers,
        json={"value": 3, "reason": "Ramadan"},
    )
    resp = await http.get(
        "/api/v1/audit-logs", headers=admin_headers, params={"entity_type": "system_settings"}
    )
    assert resp.status_code == 200
    item = resp.json()["items"][0]
    assert item["action"] == "update"
    assert item["after"] == {"key": "overdue_grace_days", "value": 3}
    assert item["reason"] == "Ramadan"
    assert item["actor_name_ar"] == "مدير النظام"

    agent = auth_for(await make_user(Role.SALES_AGENT))
    assert (await http.get("/api/v1/audit-logs", headers=agent)).status_code == 403


async def test_audit_log_is_append_only(db_session: AsyncSession, make_user: UserFactory) -> None:
    await make_user()  # produces at least one audit row
    for statement in ("UPDATE audit_logs SET action = 'x'", "DELETE FROM audit_logs"):
        with pytest.raises(DBAPIError, match="append-only"):
            async with db_session.begin_nested():
                await db_session.execute(text(statement))


# ---------------- normalisation parity ----------------


@pytest.mark.parametrize(
    "sample",
    [
        "أحمد",
        "إيمان",
        "آمنة",
        "مُحَمَّد",
        "مـحـمـد",
        "مصطفى",
        "فاطمة",
        "مؤمن",
        "هيئة",
        "شقة ٣٠٤ ۱۲",
        "Unit A-0304",
    ],
)
async def test_sql_and_python_normalise_identically(db_session: AsyncSession, sample: str) -> None:
    sql = (await db_session.execute(select(func.ar_normalize(sample)))).scalar_one()
    assert sql == ar_normalize(sample)
