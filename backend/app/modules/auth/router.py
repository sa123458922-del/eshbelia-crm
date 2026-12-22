"""Auth endpoints.

The access token (15 min) is returned in the body and kept in memory by the web app.
The refresh token (14 days, rotated on every use) lives only in an httpOnly, SameSite=Strict
cookie scoped to /api/v1/auth, so page scripts can never read it.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Header, Request, Response, status
from sqlalchemy import select

from app.api.deps import PrincipalDep, SessionDep, SettingsDep, request_actor
from app.core.clock import utcnow
from app.core.config import Settings
from app.core.errors import Problem
from app.core.permissions import permissions_for, scope_for
from app.core.rate_limit import RateLimiter, get_rate_limiter
from app.modules.auth.schemas import (
    LoginRequest,
    MeOut,
    PasswordChange,
    ProfileUpdate,
    TokenResponse,
)
from app.modules.auth.service import CSRF_HEADER, AuthService, IssuedTokens, ensure_csrf_header
from app.modules.users.models import Team, User

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE = "esh_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth"

_AUTH_ERRORS: dict[int | str, dict[str, object]] = {
    401: {"model": Problem, "description": "Not authenticated"},
    429: {"model": Problem, "description": "Rate limited"},
}


async def build_me(session: SessionDep, user: User) -> MeOut:
    team_ar = team_en = None
    if user.team_id:
        row = (
            await session.execute(select(Team.name_ar, Team.name_en).where(Team.id == user.team_id))
        ).first()
        if row:
            team_ar, team_en = row
    return MeOut.model_validate(
        {
            **{k: getattr(user, k) for k in MeOut.model_fields if hasattr(user, k)},
            "team_name_ar": team_ar,
            "team_name_en": team_en,
            "permissions": sorted(p.value for p in permissions_for(user.role)),
            "data_scope": scope_for(user.role),
        }
    )


def _set_refresh_cookie(response: Response, tokens: IssuedTokens, settings: Settings) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        tokens.refresh_token,
        max_age=int((tokens.refresh_expires_at - utcnow()).total_seconds()),
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.is_production,
        samesite="strict",
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        REFRESH_COOKIE,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.is_production,
        samesite="strict",
    )


async def _token_response(
    session: SessionDep, response: Response, tokens: IssuedTokens, settings: Settings
) -> TokenResponse:
    _set_refresh_cookie(response, tokens, settings)
    response.headers["Cache-Control"] = "no-store"
    return TokenResponse(
        access_token=tokens.access_token,
        expires_in=max(0, int((tokens.access_expires_at - utcnow()).total_seconds())),
        user=await build_me(session, tokens.user),
    )


def get_auth_service(
    session: SessionDep,
    settings: SettingsDep,
    limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
) -> AuthService:
    return AuthService(session, settings, limiter)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
RefreshCookie = Annotated[str | None, Cookie(alias=REFRESH_COOKIE, include_in_schema=False)]
CsrfHeader = Annotated[str | None, Header(alias=CSRF_HEADER, include_in_schema=False)]


@router.post("/login", response_model=TokenResponse, responses=_AUTH_ERRORS)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    service: AuthServiceDep,
    session: SessionDep,
    settings: SettingsDep,
) -> TokenResponse:
    tokens = await service.login(body.email, body.password, request_actor(request))
    return await _token_response(session, response, tokens, settings)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    responses=_AUTH_ERRORS,
    summary="Rotate the refresh cookie and get a new access token",
)
async def refresh(
    request: Request,
    response: Response,
    service: AuthServiceDep,
    session: SessionDep,
    settings: SettingsDep,
    refresh_cookie: RefreshCookie = None,
    csrf: CsrfHeader = None,
) -> TokenResponse:
    ensure_csrf_header(csrf)
    tokens = await service.refresh(refresh_cookie, request_actor(request))
    return await _token_response(session, response, tokens, settings)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    response: Response,
    service: AuthServiceDep,
    settings: SettingsDep,
    refresh_cookie: RefreshCookie = None,
    csrf: CsrfHeader = None,
) -> Response:
    ensure_csrf_header(csrf)
    await service.logout(refresh_cookie, request_actor(request))
    response.status_code = status.HTTP_204_NO_CONTENT
    _clear_refresh_cookie(response, settings)
    return response


@router.get("/me", response_model=MeOut)
async def me(principal: PrincipalDep, session: SessionDep) -> MeOut:
    return await build_me(session, principal.user)


@router.patch("/me", response_model=MeOut, summary="Update own profile")
async def update_me(body: ProfileUpdate, principal: PrincipalDep, session: SessionDep) -> MeOut:
    user = principal.user
    fields = body.model_fields_set
    if "full_name_ar" in fields and body.full_name_ar:
        user.full_name_ar = body.full_name_ar
    if "full_name_en" in fields:
        user.full_name_en = body.full_name_en
    if "phone" in fields:
        user.phone_e164 = body.phone
    if "locale" in fields and body.locale:
        user.locale = body.locale
    await session.commit()
    return await build_me(session, user)


@router.post("/change-password", response_model=TokenResponse, responses=_AUTH_ERRORS)
async def change_password(
    body: PasswordChange,
    request: Request,
    response: Response,
    principal: PrincipalDep,
    service: AuthServiceDep,
    session: SessionDep,
    settings: SettingsDep,
) -> TokenResponse:
    tokens = await service.change_password(
        principal.user,
        body.current_password,
        body.new_password,
        request_actor(request, principal.user),
    )
    return await _token_response(session, response, tokens, settings)
