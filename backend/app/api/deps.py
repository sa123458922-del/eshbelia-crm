"""Shared request dependencies: DB session, settings, current principal, permission checks."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import ErrorCode, PermissionDenied, Unauthenticated
from app.core.permissions import DataScope, Permission, Role, permissions_for, scope_for
from app.core.rate_limit import client_ip
from app.core.security import decode_access_token
from app.db.audit import Actor, set_actor
from app.db.session import get_session
from app.db.soft_delete import get_live
from app.modules.users.models import User

SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]

_bearer = HTTPBearer(auto_error=False, description="Access token from /api/v1/auth/login")

# Paths a user with a temporary password may still call.
_PASSWORD_CHANGE_ALLOWED = ("/api/v1/auth/",)


@dataclass(frozen=True, slots=True)
class Principal:
    user: User
    permissions: frozenset[Permission]

    @property
    def id(self) -> UUID:
        return self.user.id

    @property
    def role(self) -> Role:
        return self.user.role

    @property
    def scope(self) -> DataScope:
        return scope_for(self.user.role)

    def can(self, permission: Permission) -> bool:
        return permission in self.permissions


def request_actor(request: Request, user: User | None = None) -> Actor:
    return Actor(
        user_id=user.id if user else None,
        role=user.role.value if user else None,
        ip=client_ip(request),
        user_agent=(request.headers.get("user-agent") or "")[:512] or None,
    )


async def get_principal(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    if credentials is None:
        raise Unauthenticated(
            "Missing bearer token", headers={"WWW-Authenticate": 'Bearer realm="api"'}
        )
    claims = decode_access_token(credentials.credentials, settings)
    user = await get_live(session, User, claims.user_id)
    if user is None or not user.is_active:
        raise Unauthenticated("Account is disabled", code=ErrorCode.ACCOUNT_DISABLED)

    set_actor(session, request_actor(request, user))

    if user.must_change_password and not request.url.path.startswith(_PASSWORD_CHANGE_ALLOWED):
        raise PermissionDenied(
            "Change your temporary password first", code=ErrorCode.PASSWORD_CHANGE_REQUIRED
        )
    return Principal(user=user, permissions=permissions_for(user.role))


PrincipalDep = Annotated[Principal, Depends(get_principal)]


def require(*needed: Permission) -> Callable[[Principal], Awaitable[Principal]]:
    """Dependency factory: the caller must hold *all* listed permissions."""

    async def checker(principal: PrincipalDep) -> Principal:
        missing = [p for p in needed if not principal.can(p)]
        if missing:
            raise PermissionDenied(
                "You don't have permission to do this",
                extra={"required": [p.value for p in missing]},
            )
        return principal

    return checker
