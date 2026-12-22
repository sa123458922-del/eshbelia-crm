from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.deps import Principal, SessionDep, require
from app.core.errors import Problem
from app.core.permissions import Permission
from app.db.session import committed
from app.modules.inventory.service import ProjectService
from app.modules.settings.service import ProjectSettingOut, SettingOut, SettingsService

router = APIRouter(prefix="/settings", tags=["settings"])


class SettingUpdate(BaseModel):
    value: Any
    reason: str | None = Field(default=None, max_length=500)


def get_settings_service(session: SessionDep) -> SettingsService:
    return SettingsService(session)


ServiceDep = Annotated[SettingsService, Depends(get_settings_service)]


@router.get("", response_model=list[SettingOut])
async def list_settings(
    _: Annotated[Principal, Depends(require(Permission.SETTINGS_READ))], service: ServiceDep
) -> list[SettingOut]:
    return await service.list()


@router.put(
    "/{key}",
    response_model=SettingOut,
    responses={404: {"model": Problem}, 422: {"model": Problem}},
)
async def update_setting(
    key: str,
    body: SettingUpdate,
    _: Annotated[Principal, Depends(require(Permission.SETTINGS_MANAGE))],
    service: ServiceDep,
) -> SettingOut:
    return await service.set(key, body.value, reason=body.reason)


project_settings_router = APIRouter(prefix="/projects/{project_id}/settings", tags=["settings"])


class ProjectSettingUpdate(BaseModel):
    value: Any = Field(description="null removes the override")
    reason: str | None = Field(default=None, max_length=500)


@project_settings_router.get("", response_model=list[ProjectSettingOut])
async def list_project_settings(
    project_id: uuid.UUID,
    _: Annotated[Principal, Depends(require(Permission.SETTINGS_READ))],
    service: ServiceDep,
) -> list[ProjectSettingOut]:
    await ProjectService(service.session).get(project_id)
    return await service.project_overrides(project_id)


@project_settings_router.put(
    "/{key}",
    response_model=list[ProjectSettingOut],
    responses={404: {"model": Problem}, 422: {"model": Problem}},
    summary="Override a setting for one project (value null removes the override)",
)
async def update_project_setting(
    project_id: uuid.UUID,
    key: str,
    body: ProjectSettingUpdate,
    _: Annotated[Principal, Depends(require(Permission.SETTINGS_MANAGE))],
    service: ServiceDep,
) -> list[ProjectSettingOut]:
    await ProjectService(service.session).get(project_id)
    out = await service.set_for_project(project_id, key, body.value, reason=body.reason)
    return await committed(service.session, out)
