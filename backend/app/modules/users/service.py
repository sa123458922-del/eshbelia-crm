"""Users and teams: invariants live here, not in routers.

- e-mails are unique (case-insensitive) among non-deleted users
- the last active admin can't be demoted, deactivated or deleted
- nobody can change their own role or deactivate/delete themselves
- deactivation, role change and password reset revoke every session of that user
- only sales roles can be in the lead round-robin (accepts_leads)
- team leaders must hold a leading role
- a broker user logs in as exactly one broker agent (one login per agent) and has no team
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.errors import Conflict, ErrorCode, NotFound, ValidationFailed
from app.core.pagination import Page, PageParams, make_page
from app.core.permissions import (
    SALES_ROLES,
    TEAM_DIRECTOR_ROLES,
    TEAM_MANAGER_ROLES,
    Role,
)
from app.core.security import hash_password, validate_password_strength
from app.modules.auth.service import AuthService, RevokeReason
from app.modules.brokers.models import BrokerAgent
from app.modules.users.models import Team, User
from app.modules.users.repository import TeamRepository, UserRepository
from app.modules.users.schemas import (
    TeamCreate,
    TeamDetail,
    TeamOut,
    TeamUpdate,
    UserCreate,
    UserOut,
    UserSummary,
    UserUpdate,
)

_REQUIRED_USER_FIELDS = {"email", "full_name_ar", "role", "accepts_leads", "locale", "is_active"}


def _check_version(current: int, sent: int) -> None:
    if current != sent:
        raise Conflict(
            "This record was changed by someone else. Reload and try again.",
            code=ErrorCode.VERSION_CONFLICT,
            extra={"current_version": current},
        )


class UserService:
    def __init__(self, session: AsyncSession, auth: AuthService) -> None:
        self.session = session
        self.users = UserRepository(session)
        self.teams = TeamRepository(session)
        self.auth = auth

    async def get(self, user_id: uuid.UUID) -> User:
        user = await self.users.get(user_id)
        if user is None:
            raise NotFound("User not found", code=ErrorCode.USER_NOT_FOUND)
        return user

    async def list(
        self,
        params: PageParams,
        sort: str | None,
        *,
        q: str | None,
        role: Role | None,
        team_id: uuid.UUID | None,
        is_active: bool | None,
    ) -> Page[UserOut]:
        stmt = self.users.search(q=q, role=role, team_id=team_id, is_active=is_active)
        rows, total = await self.users.page(stmt, params, sort)
        return make_page([UserOut.model_validate(u) for u in rows], total, params)

    async def _ensure_team(self, team_id: uuid.UUID | None) -> None:
        if team_id is not None and await self.teams.get(team_id) is None:
            raise ValidationFailed("Team not found", code=ErrorCode.TEAM_NOT_FOUND)

    @staticmethod
    def _check_lead_pool(role: Role, accepts_leads: bool) -> None:
        if accepts_leads and role not in SALES_ROLES:
            raise ValidationFailed(
                "Only sales roles can receive leads automatically",
                extra={"field": "accepts_leads"},
            )

    async def _broker_agent(
        self,
        role: Role,
        agent_id: uuid.UUID | None,
        team_id: uuid.UUID | None,
        user_id: uuid.UUID | None = None,
    ) -> uuid.UUID | None:
        """The broker agent a user logs in as: required for brokers, refused for others."""
        if role is not Role.BROKER:
            if agent_id is not None:
                raise ValidationFailed(
                    "Only broker users are linked to a broker agent",
                    extra={"field": "broker_agent_id"},
                )
            return None
        if team_id is not None:
            raise ValidationFailed(
                "Broker users don't belong to a sales team", extra={"field": "team_id"}
            )
        if agent_id is None:
            raise ValidationFailed(
                "Choose the broker agent this user logs in as",
                code=ErrorCode.BROKER_AGENT_REQUIRED,
                extra={"field": "broker_agent_id"},
            )
        agent = await self.session.scalar(select(BrokerAgent).where(BrokerAgent.id == agent_id))
        if agent is None:
            raise ValidationFailed(
                "Broker agent not found",
                code=ErrorCode.BROKER_AGENT_NOT_FOUND,
                extra={"field": "broker_agent_id"},
            )
        taken = select(User.id).where(User.broker_agent_id == agent_id)
        if user_id is not None:
            taken = taken.where(User.id != user_id)
        if await self.session.scalar(taken.limit(1)) is not None:
            raise Conflict(
                "This broker agent already has a login",
                code=ErrorCode.BROKER_AGENT_HAS_LOGIN,
                extra={"field": "broker_agent_id"},
            )
        return agent.id

    async def create(self, data: UserCreate) -> User:
        if await self.users.email_taken(data.email):
            raise Conflict("Email already in use", code=ErrorCode.EMAIL_TAKEN)
        validate_password_strength(data.password, email=data.email)
        await self._ensure_team(data.team_id)
        self._check_lead_pool(data.role, data.accepts_leads)
        agent_id = await self._broker_agent(data.role, data.broker_agent_id, data.team_id)
        user = User(
            email=data.email,
            full_name_ar=data.full_name_ar,
            full_name_en=data.full_name_en,
            phone_e164=data.phone,
            role=data.role,
            team_id=data.team_id,
            broker_agent_id=agent_id,
            accepts_leads=data.accepts_leads,
            locale=data.locale,
            password_hash=hash_password(data.password),
            must_change_password=True,
        )
        self.session.add(user)
        await self.session.commit()
        return user

    async def update(self, user_id: uuid.UUID, data: UserUpdate, actor_id: uuid.UUID) -> User:
        user = await self.get(user_id)
        _check_version(user.version, data.version)
        fields = data.model_fields_set - {"version"}
        for name in fields & _REQUIRED_USER_FIELDS:
            if getattr(data, name) is None:
                raise ValidationFailed(f"{name} cannot be empty", extra={"field": name})

        new_role = data.role if "role" in fields and data.role else user.role
        new_active = data.is_active if "is_active" in fields else user.is_active
        is_self = user.id == actor_id

        if is_self and (new_role != user.role or new_active is False):
            raise ValidationFailed(
                "You can't change your own role or deactivate yourself",
                code=ErrorCode.CANNOT_MODIFY_SELF,
            )
        losing_admin = user.role == Role.ADMIN and (new_role != Role.ADMIN or not new_active)
        if losing_admin and await self.users.count_active_admins(exclude_id=user.id) == 0:
            raise Conflict("At least one active admin is required", code=ErrorCode.LAST_ADMIN)

        if "email" in fields and data.email != user.email:
            assert data.email is not None
            if await self.users.email_taken(data.email, exclude_id=user.id):
                raise Conflict("Email already in use", code=ErrorCode.EMAIL_TAKEN)
            user.email = data.email
        if "team_id" in fields:
            await self._ensure_team(data.team_id)
            user.team_id = data.team_id
        for name in ("full_name_ar", "full_name_en", "locale", "accepts_leads"):
            if name in fields:
                setattr(user, name, getattr(data, name))
        if "phone" in fields:
            user.phone_e164 = data.phone
        self._check_lead_pool(new_role, user.accepts_leads)
        wanted_agent = (
            data.broker_agent_id
            if "broker_agent_id" in fields
            else (user.broker_agent_id if new_role is Role.BROKER else None)
        )
        new_agent = await self._broker_agent(new_role, wanted_agent, user.team_id, user.id)

        sessions_invalid = (
            new_role != user.role
            or new_active != user.is_active
            or new_agent != user.broker_agent_id
        )
        user.broker_agent_id = new_agent
        user.role = new_role
        user.is_active = bool(new_active)
        if sessions_invalid:
            await self.auth.revoke_all(user.id, RevokeReason.ACCOUNT_CHANGED)
        await self.session.commit()
        return user

    async def reset_password(self, user_id: uuid.UUID, password: str) -> User:
        user = await self.get(user_id)
        validate_password_strength(password, email=user.email)
        user.password_hash = hash_password(password)
        user.password_changed_at = utcnow()
        user.must_change_password = True
        await self.auth.revoke_all(user.id, RevokeReason.PASSWORD_CHANGED)
        await self.session.commit()
        return user

    async def delete(self, user_id: uuid.UUID, actor_id: uuid.UUID) -> None:
        user = await self.get(user_id)
        if user.id == actor_id:
            raise ValidationFailed("You can't delete yourself", code=ErrorCode.CANNOT_MODIFY_SELF)
        if (
            user.role == Role.ADMIN
            and user.is_active
            and await self.users.count_active_admins(exclude_id=user.id) == 0
        ):
            raise Conflict("At least one active admin is required", code=ErrorCode.LAST_ADMIN)
        user.is_active = False
        user.accepts_leads = False
        user.deleted_at = utcnow()
        user.deleted_by_id = actor_id
        await self.auth.revoke_all(user.id, RevokeReason.ACCOUNT_CHANGED)
        await self.session.commit()


class TeamService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.teams = TeamRepository(session)
        self.users = UserRepository(session)

    async def get(self, team_id: uuid.UUID, *, with_members: bool = False) -> Team:
        team = await self.teams.get(team_id, with_members=with_members)
        if team is None:
            raise NotFound("Team not found", code=ErrorCode.TEAM_NOT_FOUND)
        return team

    @staticmethod
    def _out(team: Team, count: int) -> TeamOut:
        return TeamOut.model_validate(
            {
                "id": team.id,
                "name_ar": team.name_ar,
                "name_en": team.name_en,
                "manager": team.manager,
                "director": team.director,
                "is_active": team.is_active,
                "member_count": count,
                "version": team.version,
            }
        )

    async def list(
        self, params: PageParams, sort: str | None, *, q: str | None, is_active: bool | None
    ) -> Page[TeamOut]:
        rows, total = await self.teams.page(params, sort, q=q, is_active=is_active)
        counts = await self.teams.member_counts([t.id for t in rows])
        return make_page([self._out(t, counts.get(t.id, 0)) for t in rows], total, params)

    async def detail(self, team_id: uuid.UUID) -> TeamDetail:
        team = await self.get(team_id, with_members=True)
        members = sorted(
            (m for m in team.members if m.is_active and not m.is_deleted),
            key=lambda m: m.full_name_ar,
        )
        base = self._out(team, len(members))
        return TeamDetail(
            **base.model_dump(exclude={"manager", "director"}),
            manager=base.manager,
            director=base.director,
            members=[UserSummary.model_validate(m) for m in members],
        )

    async def _check_leader(
        self, user_id: uuid.UUID | None, allowed: frozenset[Role], field: str
    ) -> None:
        if user_id is None:
            return
        user = await self.users.get(user_id)
        if user is None or not user.is_active or user.role not in allowed:
            raise ValidationFailed(
                "This user can't lead the team",
                code=ErrorCode.TEAM_LEADER_ROLE_INVALID,
                extra={"field": field, "allowed_roles": sorted(r.value for r in allowed)},
            )

    async def create(self, data: TeamCreate) -> Team:
        if await self.teams.name_taken(data.name_ar):
            raise Conflict("A team with this name exists", extra={"field": "name_ar"})
        await self._check_leader(data.manager_id, TEAM_MANAGER_ROLES, "manager_id")
        await self._check_leader(data.director_id, TEAM_DIRECTOR_ROLES, "director_id")
        team = Team(
            name_ar=data.name_ar,
            name_en=data.name_en,
            manager_id=data.manager_id,
            director_id=data.director_id,
        )
        self.session.add(team)
        await self.session.commit()
        return await self.get(team.id)

    async def update(self, team_id: uuid.UUID, data: TeamUpdate) -> Team:
        team = await self.get(team_id)
        _check_version(team.version, data.version)
        fields = data.model_fields_set - {"version"}
        if "name_ar" in fields and data.name_ar and data.name_ar != team.name_ar:
            if await self.teams.name_taken(data.name_ar, exclude_id=team.id):
                raise Conflict("A team with this name exists", extra={"field": "name_ar"})
            team.name_ar = data.name_ar
        if "name_en" in fields:
            team.name_en = data.name_en
        if "manager_id" in fields:
            await self._check_leader(data.manager_id, TEAM_MANAGER_ROLES, "manager_id")
            team.manager_id = data.manager_id
        if "director_id" in fields:
            await self._check_leader(data.director_id, TEAM_DIRECTOR_ROLES, "director_id")
            team.director_id = data.director_id
        if "is_active" in fields and data.is_active is not None:
            team.is_active = data.is_active
        await self.session.commit()
        # Reload so manager/director reflect the new ids. Use team_id, not team.id: reading
        # an attribute of an expired object would lazy-load outside the async context.
        self.session.expire(team)
        return await self.get(team_id)

    async def delete(self, team_id: uuid.UUID, actor_id: uuid.UUID) -> None:
        team = await self.get(team_id)
        if (await self.teams.member_counts([team.id])).get(team.id, 0):
            raise Conflict(
                "Move the team's members to another team first", code=ErrorCode.TEAM_HAS_MEMBERS
            )
        team.deleted_at = utcnow()
        team.deleted_by_id = actor_id
        team.is_active = False
        await self.session.commit()
