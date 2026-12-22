from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ErrorCode, FieldError, NotFound, ValidationFailed
from app.core.logging import get_logger
from app.db.audit import record
from app.modules.audit.models import AuditAction
from app.modules.settings.models import ProjectSetting, SystemSetting
from app.modules.settings.registry import SETTINGS, SettingDef

log = get_logger(__name__)


class ProjectSettingOut(BaseModel):
    key: str
    value: Any
    description_ar: str
    description_en: str


class SettingOut(BaseModel):
    key: str
    value: Any
    default: Any
    is_default: bool
    description_ar: str
    description_en: str
    project_override: bool


def _definition(key: str) -> SettingDef:
    definition = SETTINGS.get(key)
    if definition is None:
        raise NotFound(f"Unknown setting '{key}'", code=ErrorCode.SETTING_UNKNOWN)
    return definition


class SettingsService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _stored(self) -> dict[str, Any]:
        rows = (await self.session.execute(select(SystemSetting))).scalars()
        return {row.key: row.value for row in rows}

    async def get(self, key: str) -> Any:
        """Typed value (stored, or the default)."""
        definition = _definition(key)
        row = await self.session.get(SystemSetting, key)
        if row is None:
            return definition.validate(definition.default)
        try:
            return definition.validate(row.value)
        except ValidationError:
            log.error("invalid_stored_setting", key=key)
            return definition.validate(definition.default)

    async def for_project(self, key: str, project_id: uuid.UUID | None) -> Any:
        """The project's own value when it has one, else the system value."""
        definition = _definition(key)
        if project_id is not None and definition.project_override:
            row = await self.session.get(ProjectSetting, (project_id, key))
            if row is not None:
                try:
                    return definition.validate(row.value)
                except ValidationError:
                    log.error("invalid_project_setting", key=key, project_id=str(project_id))
        return await self.get(key)

    async def project_overrides(self, project_id: uuid.UUID) -> list[ProjectSettingOut]:
        rows = await self.session.scalars(
            select(ProjectSetting)
            .where(ProjectSetting.project_id == project_id)
            .order_by(ProjectSetting.key)
        )
        return [
            ProjectSettingOut(
                key=row.key,
                value=row.value,
                description_ar=SETTINGS[row.key].description_ar,
                description_en=SETTINGS[row.key].description_en,
            )
            for row in rows
            if row.key in SETTINGS
        ]

    async def set_for_project(
        self, project_id: uuid.UUID, key: str, value: Any | None, *, reason: str | None = None
    ) -> list[ProjectSettingOut]:
        """Set (or, with ``value=None``, remove) a project's override. The caller commits."""
        definition = _definition(key)
        if not definition.project_override:
            raise ValidationFailed(
                f"'{key}' can't be set per project", code=ErrorCode.SETTING_INVALID
            )
        normalised = None if value is None else self._normalise(definition, key, value)
        row = await self.session.get(ProjectSetting, (project_id, key))
        before = row.value if row else None
        if normalised is None:
            if row is not None:
                await self.session.delete(row)
        elif row is None:
            self.session.add(ProjectSetting(project_id=project_id, key=key, value=normalised))
        else:
            row.value = normalised
        record(
            self.session,
            AuditAction.UPDATE,
            "project_settings",
            project_id,
            before={"key": key, "value": before},
            after={"key": key, "value": normalised},
            reason=reason,
        )
        await self.session.flush()
        return await self.project_overrides(project_id)

    @staticmethod
    def _normalise(definition: SettingDef, key: str, value: Any) -> Any:
        try:
            return definition.dump(definition.validate(value))
        except ValidationError as exc:
            raise ValidationFailed(
                f"Invalid value for '{key}'",
                code=ErrorCode.SETTING_INVALID,
                errors=[
                    FieldError(
                        field=".".join(str(p) for p in ("value", *err["loc"])),
                        message=err["msg"],
                        code=err["type"],
                    )
                    for err in exc.errors()
                ],
            ) from exc

    async def list(self) -> list[SettingOut]:
        stored = await self._stored()
        out = []
        for key, d in SETTINGS.items():
            default = d.dump(d.validate(d.default))
            value = stored.get(key, default)
            out.append(
                SettingOut(
                    key=key,
                    value=value,
                    default=default,
                    is_default=key not in stored,
                    description_ar=d.description_ar,
                    description_en=d.description_en,
                    project_override=d.project_override,
                )
            )
        return out

    async def set(self, key: str, value: Any, *, reason: str | None = None) -> SettingOut:
        definition = _definition(key)
        normalised = self._normalise(definition, key, value)
        row = await self.session.get(SystemSetting, key)
        before = row.value if row else None
        if row is None:
            self.session.add(SystemSetting(key=key, value=normalised))
        else:
            row.value = normalised
        record(
            self.session,
            AuditAction.UPDATE,
            "system_settings",
            None,
            before={"key": key, "value": before},
            after={"key": key, "value": normalised},
            reason=reason,
        )
        await self.session.commit()
        return next(s for s in await self.list() if s.key == key)
