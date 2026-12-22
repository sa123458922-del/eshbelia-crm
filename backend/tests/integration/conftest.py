"""Fixtures shared by the CRM integration tests: an API helper, teams, a project."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Role
from app.modules.users.models import Team, User
from tests.conftest import UserFactory

Auth = Callable[[User], dict[str, str]]
API = "/api/v1"
PHONE_A = "01012345678"
PHONE_B = "01112345678"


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


async def route_to(crm: Api, admin: User, team: Team | None, *, auto: bool = True) -> None:
    value = {"default_team_id": str(team.id) if team else None, "auto_assign": auto}
    await crm.ok(admin, "PUT", "/settings/lead_routing", json={"value": value})


async def project_for(crm: Api, admin: User, code: str = "SD7") -> Any:
    return await crm.ok(
        admin,
        "POST",
        "/projects",
        201,
        json={"code": code, "name_ar": "إشبيلية السابع", "city": "مدينة السادات"},
    )
