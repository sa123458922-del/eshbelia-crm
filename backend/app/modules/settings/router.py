from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.deps import Principal, SessionDep, require
from app.core.errors import Problem
from app.core.permissions import Permission
from app.modules.settings.service import SettingOut, SettingsService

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
