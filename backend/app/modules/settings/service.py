from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ErrorCode, FieldError, NotFound, ValidationFailed
from app.core.logging import get_logger
from app.db.audit import record
from app.modules.audit.models import AuditAction
from app.modules.settings.models import SystemSetting
from app.modules.settings.registry import SETTINGS, SettingDef

log = get_logger(__name__)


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
        try:
            normalised = definition.dump(definition.validate(value))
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
