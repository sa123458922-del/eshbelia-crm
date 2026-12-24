from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from app.api.deps import Principal, PrincipalDep, SessionDep
from app.core.errors import Problem
from app.core.pagination import Page, PageParams, page_params
from app.db.session import committed
from app.modules.notifications.catalog import Category
from app.modules.notifications.schemas import (
    NotificationOut,
    NotificationSummary,
    PreferenceOut,
    PreferencesUpdate,
    ReadAllOut,
)
from app.modules.notifications.service import NotificationService

router = APIRouter(prefix="/notifications", tags=["notifications"])

_ERRORS: dict[int | str, dict[str, object]] = {404: {"model": Problem}, 422: {"model": Problem}}

Pagination = Annotated[PageParams, Depends(page_params)]
Lang = Annotated[
    Literal["ar", "en"] | None,
    Query(description="Language of titles and bodies; defaults to the user's own"),
]


def _service(session: SessionDep) -> NotificationService:
    return NotificationService(session)


Notifications = Annotated[NotificationService, Depends(_service)]


def _lang(principal: Principal, lang: str | None) -> str:
    return lang or (principal.user.locale if principal.user.locale in ("ar", "en") else "ar")


@router.get("", response_model=Page[NotificationOut], summary="My notifications, newest first")
async def list_notifications(
    principal: PrincipalDep,
    service: Notifications,
    params: Pagination,
    lang: Lang = None,
    unread_only: bool = False,
    category: Category | None = None,
) -> Page[NotificationOut]:
    return await service.list(
        principal, params, lang=_lang(principal, lang), unread_only=unread_only, category=category
    )


@router.get("/summary", response_model=NotificationSummary, summary="Unread count (the bell)")
async def summary(principal: PrincipalDep, service: Notifications) -> NotificationSummary:
    return NotificationSummary(unread=await service.unread_count(principal))


@router.post(
    "/{notification_id}/read", response_model=NotificationOut, responses=_ERRORS, summary="Read"
)
async def mark_read(
    notification_id: uuid.UUID,
    principal: PrincipalDep,
    service: Notifications,
    lang: Lang = None,
) -> NotificationOut:
    out = await service.mark(principal, notification_id, read=True, lang=_lang(principal, lang))
    return await committed(service.session, out)


@router.post(
    "/{notification_id}/unread",
    response_model=NotificationOut,
    responses=_ERRORS,
    summary="Mark as unread",
)
async def mark_unread(
    notification_id: uuid.UUID,
    principal: PrincipalDep,
    service: Notifications,
    lang: Lang = None,
) -> NotificationOut:
    out = await service.mark(principal, notification_id, read=False, lang=_lang(principal, lang))
    return await committed(service.session, out)


@router.post("/read-all", response_model=ReadAllOut, summary="Mark all (or one category) read")
async def read_all(
    principal: PrincipalDep,
    service: Notifications,
    category: Category | None = None,
) -> ReadAllOut:
    marked = await service.read_all(principal, category)
    return await committed(service.session, ReadAllOut(marked=marked))


@router.get(
    "/preferences",
    response_model=list[PreferenceOut],
    summary="What I'm told about, and how",
    description="Only the kinds this user can receive, given their role.",
)
async def preferences(
    principal: PrincipalDep, service: Notifications, lang: Lang = None
) -> list[PreferenceOut]:
    return await service.preferences(principal, _lang(principal, lang))


@router.put(
    "/preferences",
    response_model=list[PreferenceOut],
    responses=_ERRORS,
    summary="Change some of my preferences",
    description="Only the kinds listed change. A kind set back to its default stores nothing.",
)
async def set_preferences(
    data: PreferencesUpdate,
    principal: PrincipalDep,
    service: Notifications,
    lang: Lang = None,
) -> list[PreferenceOut]:
    out = await service.set_preferences(principal, data.items, _lang(principal, lang))
    return await committed(service.session, out)
