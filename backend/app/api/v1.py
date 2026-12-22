"""Version 1 API. Module routers are mounted here as phases land."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.config import get_settings


class MetaInfo(BaseModel):
    name: str
    version: str
    default_locale: str
    locales: list[str]
    currency: str
    timezone: str


api_router = APIRouter(prefix="/api/v1")


@api_router.get("/meta", response_model=MetaInfo, tags=["meta"], summary="Public app metadata")
async def meta() -> MetaInfo:
    settings = get_settings()
    return MetaInfo(
        name=settings.app_name,
        version=settings.app_version,
        default_locale=settings.app_default_locale,
        locales=["ar", "en"],
        currency=settings.app_currency,
        timezone=settings.app_timezone,
    )
