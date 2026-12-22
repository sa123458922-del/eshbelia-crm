from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import Principal, SessionDep, SettingsDep, require
from app.core.errors import Problem
from app.core.pagination import Page, PageParams, page_params
from app.core.permissions import Permission, Role
from app.modules.auth.service import AuthService
from app.modules.users.schemas import (
    PasswordReset,
    TeamCreate,
    TeamDetail,
    TeamOut,
    TeamUpdate,
    UserCreate,
    UserOut,
    UserUpdate,
)
from app.modules.users.service import TeamService, UserService

users_router = APIRouter(prefix="/users", tags=["users"])
teams_router = APIRouter(prefix="/teams", tags=["teams"])

_ERRORS: dict[int | str, dict[str, object]] = {
    403: {"model": Problem},
    404: {"model": Problem},
    409: {"model": Problem},
}

Pagination = Annotated[PageParams, Depends(page_params)]
Sort = Annotated[str | None, Query(description="e.g. -created_at,full_name_ar")]
Search = Annotated[str | None, Query(max_length=100, description="Name, email or phone")]


def get_user_service(session: SessionDep, settings: SettingsDep) -> UserService:
    return UserService(session, AuthService(session, settings))


def get_team_service(session: SessionDep) -> TeamService:
    return TeamService(session)


UserServiceDep = Annotated[UserService, Depends(get_user_service)]
TeamServiceDep = Annotated[TeamService, Depends(get_team_service)]
CanReadUsers = Annotated[Principal, Depends(require(Permission.USERS_READ))]
CanManageUsers = Annotated[Principal, Depends(require(Permission.USERS_MANAGE))]
CanReadTeams = Annotated[Principal, Depends(require(Permission.TEAMS_READ))]
CanManageTeams = Annotated[Principal, Depends(require(Permission.TEAMS_MANAGE))]


# ---------------- users ----------------


@users_router.get("", response_model=Page[UserOut], responses=_ERRORS)
async def list_users(
    _: CanReadUsers,
    service: UserServiceDep,
    pagination: Pagination,
    sort: Sort = None,
    q: Search = None,
    role: Role | None = None,
    team_id: uuid.UUID | None = None,
    is_active: bool | None = None,
) -> Page[UserOut]:
    return await service.list(
        pagination, sort, q=q, role=role, team_id=team_id, is_active=is_active
    )


@users_router.post(
    "", response_model=UserOut, status_code=status.HTTP_201_CREATED, responses=_ERRORS
)
async def create_user(body: UserCreate, _: CanManageUsers, service: UserServiceDep) -> UserOut:
    return UserOut.model_validate(await service.create(body))


@users_router.get("/{user_id}", response_model=UserOut, responses=_ERRORS)
async def get_user(user_id: uuid.UUID, _: CanReadUsers, service: UserServiceDep) -> UserOut:
    return UserOut.model_validate(await service.get(user_id))


@users_router.patch("/{user_id}", response_model=UserOut, responses=_ERRORS)
async def update_user(
    user_id: uuid.UUID, body: UserUpdate, principal: CanManageUsers, service: UserServiceDep
) -> UserOut:
    return UserOut.model_validate(await service.update(user_id, body, principal.id))


@users_router.post(
    "/{user_id}/reset-password",
    response_model=UserOut,
    responses=_ERRORS,
    summary="Set a temporary password (user must change it at next sign-in)",
)
async def reset_password(
    user_id: uuid.UUID, body: PasswordReset, _: CanManageUsers, service: UserServiceDep
) -> UserOut:
    return UserOut.model_validate(await service.reset_password(user_id, body.password))


@users_router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT, responses=_ERRORS)
async def delete_user(
    user_id: uuid.UUID, principal: CanManageUsers, service: UserServiceDep
) -> None:
    await service.delete(user_id, principal.id)


# ---------------- teams ----------------


@teams_router.get("", response_model=Page[TeamOut], responses=_ERRORS)
async def list_teams(
    _: CanReadTeams,
    service: TeamServiceDep,
    pagination: Pagination,
    sort: Sort = None,
    q: Search = None,
    is_active: bool | None = None,
) -> Page[TeamOut]:
    return await service.list(pagination, sort, q=q, is_active=is_active)


@teams_router.post(
    "", response_model=TeamDetail, status_code=status.HTTP_201_CREATED, responses=_ERRORS
)
async def create_team(body: TeamCreate, _: CanManageTeams, service: TeamServiceDep) -> TeamDetail:
    team = await service.create(body)
    return await service.detail(team.id)


@teams_router.get("/{team_id}", response_model=TeamDetail, responses=_ERRORS)
async def get_team(team_id: uuid.UUID, _: CanReadTeams, service: TeamServiceDep) -> TeamDetail:
    return await service.detail(team_id)


@teams_router.patch("/{team_id}", response_model=TeamDetail, responses=_ERRORS)
async def update_team(
    team_id: uuid.UUID, body: TeamUpdate, _: CanManageTeams, service: TeamServiceDep
) -> TeamDetail:
    await service.update(team_id, body)
    return await service.detail(team_id)


@teams_router.delete("/{team_id}", status_code=status.HTTP_204_NO_CONTENT, responses=_ERRORS)
async def delete_team(
    team_id: uuid.UUID, principal: CanManageTeams, service: TeamServiceDep
) -> None:
    await service.delete(team_id, principal.id)
