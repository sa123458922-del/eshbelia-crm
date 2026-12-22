from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.arabic import ar_normalize, like_pattern
from app.core.pagination import PageParams, Sorter, paginate
from app.core.permissions import Role
from app.db.soft_delete import get_live
from app.modules.users.models import Team, User

USER_SORTER = Sorter(
    {
        "full_name_ar": User.full_name_ar,
        "full_name_en": User.full_name_en,
        "email": User.email,
        "role": User.role,
        "created_at": User.created_at,
        "last_login_at": User.last_login_at,
    },
    default="full_name_ar",
    tiebreaker=User.id,
)

TEAM_SORTER = Sorter(
    {"name_ar": Team.name_ar, "name_en": Team.name_en, "created_at": Team.created_at},
    default="name_ar",
    tiebreaker=Team.id,
)


def _search_text() -> Any:
    return func.ar_normalize(
        func.concat_ws(" ", User.full_name_ar, User.full_name_en, User.email, User.phone_e164)
    )


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, user_id: uuid.UUID) -> User | None:
        return await get_live(self.session, User, user_id)

    async def get_by_email(self, email: str) -> User | None:
        stmt = select(User).where(User.email == email.strip().lower())
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def email_taken(self, email: str, *, exclude_id: uuid.UUID | None = None) -> bool:
        stmt = select(User.id).where(User.email == email)
        if exclude_id:
            stmt = stmt.where(User.id != exclude_id)
        return (await self.session.execute(stmt.limit(1))).first() is not None

    async def count_active_admins(self, *, exclude_id: uuid.UUID | None = None) -> int:
        stmt = select(func.count()).where(User.role == Role.ADMIN, User.is_active.is_(True))
        if exclude_id:
            stmt = stmt.where(User.id != exclude_id)
        return (await self.session.execute(stmt)).scalar_one()

    def search(
        self,
        *,
        q: str | None = None,
        role: Role | None = None,
        team_id: uuid.UUID | None = None,
        is_active: bool | None = None,
    ) -> Select[User]:
        stmt = select(User)
        if q and q.strip():
            stmt = stmt.where(_search_text().like(like_pattern(ar_normalize(q.strip())), "\\"))
        if role is not None:
            stmt = stmt.where(User.role == role)
        if team_id is not None:
            stmt = stmt.where(User.team_id == team_id)
        if is_active is not None:
            stmt = stmt.where(User.is_active.is_(is_active))
        return stmt

    async def page(
        self, stmt: Select[User], params: PageParams, sort: str | None
    ) -> tuple[list[User], int]:
        return await paginate(self.session, stmt, params, USER_SORTER.parse(sort))


class TeamRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _base(self) -> Select[Team]:
        return select(Team).options(selectinload(Team.manager), selectinload(Team.director))

    async def get(self, team_id: uuid.UUID, *, with_members: bool = False) -> Team | None:
        stmt = self._base().where(Team.id == team_id)
        if with_members:
            stmt = stmt.options(selectinload(Team.members))
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def name_taken(self, name_ar: str, *, exclude_id: uuid.UUID | None = None) -> bool:
        stmt = select(Team.id).where(func.lower(Team.name_ar) == name_ar.lower())
        if exclude_id:
            stmt = stmt.where(Team.id != exclude_id)
        return (await self.session.execute(stmt.limit(1))).first() is not None

    async def member_counts(self, team_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
        if not team_ids:
            return {}
        stmt = (
            select(User.team_id, func.count())
            .where(User.team_id.in_(team_ids), User.is_active.is_(True))
            .group_by(User.team_id)
        )
        rows = (await self.session.execute(stmt)).all()
        return {row[0]: row[1] for row in rows if row[0] is not None}

    async def page(
        self, params: PageParams, sort: str | None, *, q: str | None, is_active: bool | None
    ) -> tuple[list[Team], int]:
        stmt = self._base()
        if q and q.strip():
            text = func.ar_normalize(func.concat_ws(" ", Team.name_ar, Team.name_en))
            stmt = stmt.where(text.like(like_pattern(ar_normalize(q.strip())), "\\"))
        if is_active is not None:
            stmt = stmt.where(Team.is_active.is_(is_active))
        return await paginate(self.session, stmt, params, TEAM_SORTER.parse(sort))
