"""Writing notices and reading them back.

Business services call :func:`notify` with a :class:`Notice` inside their own transaction.
It works out who should hear about it, applies each person's preferences and stores one
row per person. Nothing is sent from here: email leaves later from those rows (see
``delivery``), so a request never waits on a mail server.

Who hears about a notice:

- the users it names (``to``), or, for an audience kind that names no one, everyone whose
  role holds the kind's permission; a team-scoped role (a Sales Manager) only for its own
  team, an own-scoped role (an agent) only when named
- broker kinds go to the portal logins of the notice's broker company
- never the person whose action caused it, nor an inactive account
"""

from __future__ import annotations

import builtins
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from sqlalchemy import and_, false, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Principal
from app.core.clock import utcnow
from app.core.errors import ErrorCode, NotFound, ValidationFailed
from app.core.pagination import Page, PageParams, make_page, paginate
from app.core.permissions import DataScope, Permission, Role, permissions_for, scope_for
from app.modules.brokers.models import BrokerAgent
from app.modules.notifications.catalog import (
    CATALOG,
    Audience,
    Category,
    EntityType,
    Kind,
    KindSpec,
    label,
    link,
    render,
)
from app.modules.notifications.models import EmailStatus, Notification, NotificationPreference
from app.modules.notifications.schemas import (
    NotificationOut,
    PreferenceIn,
    PreferenceOut,
)
from app.modules.users.models import User


@dataclass(frozen=True, slots=True)
class Notice:
    kind: Kind
    entity_type: EntityType
    entity_id: uuid.UUID
    params: Mapping[str, Any] = field(default_factory=dict)
    to: tuple[uuid.UUID | None, ...] = ()  # named recipients; None entries are ignored
    actor_id: uuid.UUID | None = None  # whoever caused it: never told about their own act
    team_id: uuid.UUID | None = None  # the record's team, for team-scoped audiences
    company_id: uuid.UUID | None = None  # the broker company, for broker kinds
    roles: frozenset[Role] | None = None  # narrows an audience further (discount limits)


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal | uuid.UUID):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    return value


def roles_with(permission: Permission) -> list[Role]:
    return [role for role in Role if permission in permissions_for(role)]


def offered_to(role: Role, spec: KindSpec) -> bool:
    """Whether a user of ``role`` can receive this kind (and sees it in preferences)."""
    if spec.permission not in permissions_for(role):
        return False
    return (spec.audience is Audience.BROKER) == (role is Role.BROKER)


async def _recipients(session: AsyncSession, notice: Notice, spec: KindSpec) -> list[User]:
    roles = [r for r in Role if offered_to(r, spec)]
    if notice.roles is not None:
        roles = [r for r in roles if r in notice.roles]
    if not roles:
        return []
    stmt = select(User).where(User.is_active.is_(True), User.role.in_(roles))
    named = {user_id for user_id in notice.to if user_id is not None}
    if named:
        stmt = stmt.where(User.id.in_(named))
    elif spec.audience is Audience.BROKER:
        if notice.company_id is None:
            return []
        stmt = stmt.join(BrokerAgent, BrokerAgent.id == User.broker_agent_id).where(
            BrokerAgent.broker_company_id == notice.company_id, BrokerAgent.is_active.is_(True)
        )
    elif spec.audience is Audience.PERMISSION:
        everywhere = [r for r in roles if scope_for(r) is DataScope.ALL]
        team_wide = [r for r in roles if scope_for(r) is DataScope.TEAM]
        stmt = stmt.where(
            or_(
                User.role.in_(everywhere),
                and_(User.role.in_(team_wide), User.team_id == notice.team_id)
                if notice.team_id is not None and team_wide
                else false(),
            )
        )
    else:
        return []
    if notice.actor_id is not None:
        stmt = stmt.where(User.id != notice.actor_id)
    return list((await session.scalars(stmt.order_by(User.id))).all())


async def notify(session: AsyncSession, notice: Notice) -> int:
    """Store the notice for everyone who should get it; returns how many rows were written.
    Flushes, never commits: it belongs to the caller's transaction."""
    spec = CATALOG[notice.kind]
    users = await _recipients(session, notice, spec)
    if not users:
        return 0
    chosen = {
        p.user_id: p
        for p in await session.scalars(
            select(NotificationPreference).where(
                NotificationPreference.kind == notice.kind.value,
                NotificationPreference.user_id.in_([u.id for u in users]),
            )
        )
    }
    params = {key: _jsonable(value) for key, value in notice.params.items()}
    rows = []
    for user in users:
        pref = chosen.get(user.id)
        in_app = pref.in_app if pref else True
        email = pref.email if pref else spec.email
        if not (in_app or email):
            continue
        rows.append(
            Notification(
                user_id=user.id,
                kind=notice.kind.value,
                category=spec.category.value,
                params=params,
                entity_type=notice.entity_type.value,
                entity_id=notice.entity_id,
                in_app=in_app,
                email_status=EmailStatus.PENDING if email else EmailStatus.NONE,
            )
        )
    session.add_all(rows)
    await session.flush()
    return len(rows)


def present(row: Notification, lang: str, *, broker: bool) -> NotificationOut:
    kind = Kind(row.kind)
    title, body = render(kind, row.params, lang)
    entity_type = EntityType(row.entity_type)
    return NotificationOut(
        id=row.id,
        kind=kind,
        category=Category(row.category),
        title=title,
        body=body,
        link=link(entity_type, str(row.entity_id), broker=broker),
        entity_type=entity_type,
        entity_id=row.entity_id,
        created_at=row.created_at,
        read_at=row.read_at,
    )


_KNOWN_KINDS = [k.value for k in Kind]


class NotificationService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @staticmethod
    def _mine(principal: Principal) -> list[Any]:
        return [
            Notification.user_id == principal.id,
            Notification.in_app.is_(True),
            Notification.kind.in_(_KNOWN_KINDS),
        ]

    async def list(
        self,
        principal: Principal,
        params: PageParams,
        *,
        lang: str,
        unread_only: bool = False,
        category: Category | None = None,
    ) -> Page[NotificationOut]:
        stmt = select(Notification).where(*self._mine(principal))
        if unread_only:
            stmt = stmt.where(Notification.read_at.is_(None))
        if category is not None:
            stmt = stmt.where(Notification.category == category.value)
        rows, total = await paginate(
            self.session,
            stmt,
            params,
            order_by=(Notification.created_at.desc(), Notification.id.desc()),
        )
        broker = principal.role is Role.BROKER
        return make_page([present(r, lang, broker=broker) for r in rows], total, params)

    async def unread_count(self, principal: Principal) -> int:
        count = await self.session.scalar(
            select(func.count())
            .select_from(Notification)
            .where(*self._mine(principal), Notification.read_at.is_(None))
        )
        return int(count or 0)

    async def _own(self, principal: Principal, notification_id: uuid.UUID) -> Notification:
        row = await self.session.scalar(
            select(Notification).where(Notification.id == notification_id, *self._mine(principal))
        )
        if row is None:
            raise NotFound("Notification not found", code=ErrorCode.NOTIFICATION_NOT_FOUND)
        return row

    async def mark(
        self, principal: Principal, notification_id: uuid.UUID, *, read: bool, lang: str
    ) -> NotificationOut:
        row = await self._own(principal, notification_id)
        if read and row.read_at is None:
            row.read_at = utcnow()
        elif not read:
            row.read_at = None
        await self.session.flush()
        return present(row, lang, broker=principal.role is Role.BROKER)

    async def read_all(self, principal: Principal, category: Category | None = None) -> int:
        stmt = (
            update(Notification)
            .where(*self._mine(principal), Notification.read_at.is_(None))
            .values(read_at=utcnow())
            .execution_options(synchronize_session=False)
        )
        if category is not None:
            stmt = stmt.where(Notification.category == category.value)
        result = await self.session.execute(stmt)
        return int(getattr(result, "rowcount", 0) or 0)

    # ---------------- preferences ----------------

    async def preferences(self, principal: Principal, lang: str) -> builtins.list[PreferenceOut]:
        chosen = {
            p.kind: p
            for p in await self.session.scalars(
                select(NotificationPreference).where(NotificationPreference.user_id == principal.id)
            )
        }
        out = []
        for kind, spec in CATALOG.items():
            if not offered_to(principal.role, spec):
                continue
            pref = chosen.get(kind.value)
            out.append(
                PreferenceOut(
                    kind=kind,
                    category=spec.category,
                    label=label(kind, lang),
                    in_app=pref.in_app if pref else True,
                    email=pref.email if pref else spec.email,
                    default_email=spec.email,
                )
            )
        return out

    async def set_preferences(
        self, principal: Principal, items: Iterable[PreferenceIn], lang: str
    ) -> builtins.list[PreferenceOut]:
        wanted: dict[Kind, PreferenceIn] = {}
        for item in items:
            if not offered_to(principal.role, CATALOG[item.kind]):
                raise ValidationFailed(
                    "You don't receive this kind of notification",
                    code=ErrorCode.NOTIFICATION_KIND_UNAVAILABLE,
                    extra={"kind": item.kind.value},
                )
            wanted[item.kind] = item
        existing = {
            p.kind: p
            for p in await self.session.scalars(
                select(NotificationPreference)
                .where(
                    NotificationPreference.user_id == principal.id,
                    NotificationPreference.kind.in_([k.value for k in wanted]),
                )
                .with_for_update()
            )
        }
        for kind, item in wanted.items():
            spec = CATALOG[kind]
            pref = existing.get(kind.value)
            if item.in_app and item.email == spec.email:
                if pref is not None:  # back to the default: no row needed
                    await self.session.delete(pref)
                continue
            if pref is None:
                self.session.add(
                    NotificationPreference(
                        user_id=principal.id, kind=kind.value, in_app=item.in_app, email=item.email
                    )
                )
            else:
                pref.in_app, pref.email = item.in_app, item.email
        await self.session.flush()
        return await self.preferences(principal, lang)
