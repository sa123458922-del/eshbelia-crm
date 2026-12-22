"""Login, refresh-token rotation (with reuse detection), logout, password change."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.config import Settings
from app.core.errors import ErrorCode, PermissionDenied, Unauthenticated, ValidationFailed
from app.core.logging import get_logger
from app.core.rate_limit import RateLimiter, too_many
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_token,
    validate_password_strength,
    verify_password,
)
from app.db.audit import Actor, record, set_actor
from app.modules.audit.models import AuditAction
from app.modules.auth.models import RefreshToken
from app.modules.users.models import User
from app.modules.users.repository import UserRepository

log = get_logger(__name__)

# A refresh token presented again within this window after rotation is treated as a
# benign race (two tabs refreshing at once), not theft.
ROTATION_GRACE = timedelta(seconds=30)

LOGIN_FAILURES_PER_EMAIL = 5
LOGIN_FAILURE_WINDOW = 15 * 60
LOGIN_ATTEMPTS_PER_IP = 20
LOGIN_IP_WINDOW = 60


class RevokeReason:
    ROTATED = "rotated"
    LOGOUT = "logout"
    REUSE = "reuse_detected"
    PASSWORD_CHANGED = "password_changed"
    ACCOUNT_CHANGED = "account_changed"


@dataclass(frozen=True, slots=True)
class IssuedTokens:
    user: User
    access_token: str
    access_expires_at: datetime
    refresh_token: str
    refresh_expires_at: datetime


class AuthService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        limiter: RateLimiter | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.limiter = limiter
        self.users = UserRepository(session)

    # ---------------- tokens ----------------

    async def _issue(
        self, user: User, actor: Actor, *, family_id: uuid.UUID | None = None
    ) -> tuple[IssuedTokens, RefreshToken]:
        now = utcnow()
        access, access_exp = create_access_token(
            user_id=user.id, role=user.role.value, settings=self.settings, now=now
        )
        raw = generate_refresh_token()
        refresh_exp = now + timedelta(days=self.settings.refresh_token_ttl_days)
        row = RefreshToken(
            id=uuid.uuid4(),
            user_id=user.id,
            family_id=family_id or uuid.uuid4(),
            token_hash=hash_token(raw),
            expires_at=refresh_exp,
            ip=actor.ip,
            user_agent=actor.user_agent,
        )
        self.session.add(row)
        return IssuedTokens(user, access, access_exp, raw, refresh_exp), row

    async def revoke_all(self, user_id: uuid.UUID, reason: str) -> None:
        await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=utcnow(), revoked_reason=reason)
        )

    async def _revoke_family(self, family_id: uuid.UUID, reason: str) -> None:
        await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=utcnow(), revoked_reason=reason)
        )

    # ---------------- login ----------------

    async def login(self, email: str, password: str, actor: Actor) -> IssuedTokens:
        email = email.strip().lower()
        email_key = f"login-fail:{email}"
        if self.limiter:
            ip_check = await self.limiter.hit(
                f"login-ip:{actor.ip}", limit=LOGIN_ATTEMPTS_PER_IP, window=LOGIN_IP_WINDOW
            )
            if not ip_check.allowed:
                raise too_many(ip_check, "Too many login attempts from this address")
            failures = await self.limiter.peek(
                email_key, limit=LOGIN_FAILURES_PER_EMAIL, window=LOGIN_FAILURE_WINDOW
            )
            if not failures.allowed:
                raise too_many(failures, "Too many failed attempts for this account")

        user = await self.users.get_by_email(email)
        ok, needs_rehash = verify_password(user.password_hash if user else None, password)
        set_actor(self.session, Actor(user.id if user else None, None, actor.ip, actor.user_agent))

        if user is None or not ok:
            if self.limiter:
                await self.limiter.hit(
                    email_key, limit=LOGIN_FAILURES_PER_EMAIL, window=LOGIN_FAILURE_WINDOW
                )
            record(
                self.session,
                AuditAction.LOGIN_FAILED,
                "users",
                user.id if user else None,
                after={"email": email},
            )
            await self.session.commit()
            raise Unauthenticated(
                "Email or password is incorrect", code=ErrorCode.INVALID_CREDENTIALS
            )

        if not user.is_active:
            raise Unauthenticated("Account is disabled", code=ErrorCode.ACCOUNT_DISABLED)

        if self.limiter:
            await self.limiter.reset(email_key, window=LOGIN_FAILURE_WINDOW)
        set_actor(self.session, Actor(user.id, user.role.value, actor.ip, actor.user_agent))
        if needs_rehash:
            user.password_hash = hash_password(password)
        user.last_login_at = utcnow()
        tokens, _ = await self._issue(user, actor)
        record(self.session, AuditAction.LOGIN, "users", user.id)
        await self.session.commit()
        log.info("login", user_id=str(user.id))
        return tokens

    # ---------------- refresh ----------------

    async def refresh(self, raw_token: str | None, actor: Actor) -> IssuedTokens:
        if not raw_token:
            raise Unauthenticated("No session", code=ErrorCode.REFRESH_INVALID)
        stmt = (
            select(RefreshToken)
            .where(RefreshToken.token_hash == hash_token(raw_token))
            .with_for_update()
        )
        row = (await self.session.execute(stmt)).scalar_one_or_none()
        if row is None:
            raise Unauthenticated("Session not found", code=ErrorCode.REFRESH_INVALID)

        now = utcnow()
        if row.revoked_at is not None:
            benign_race = (
                row.revoked_reason == RevokeReason.ROTATED
                and now - row.revoked_at <= ROTATION_GRACE
            )
            if not benign_race:
                await self._revoke_family(row.family_id, RevokeReason.REUSE)
                set_actor(self.session, Actor(row.user_id, None, actor.ip, actor.user_agent))
                record(
                    self.session,
                    AuditAction.STATE_CHANGE,
                    "users",
                    row.user_id,
                    reason="refresh token reuse detected; all sessions in family revoked",
                )
                await self.session.commit()
                log.warning("refresh_token_reuse", user_id=str(row.user_id))
                raise Unauthenticated("Session revoked", code=ErrorCode.REFRESH_REUSED)

        if row.expires_at <= now:
            raise Unauthenticated("Session expired", code=ErrorCode.REFRESH_INVALID)

        user = await self.users.get(row.user_id)
        if user is None or not user.is_active:
            await self._revoke_family(row.family_id, RevokeReason.ACCOUNT_CHANGED)
            await self.session.commit()
            raise Unauthenticated("Account is disabled", code=ErrorCode.ACCOUNT_DISABLED)

        tokens, new_row = await self._issue(user, actor, family_id=row.family_id)
        if row.revoked_at is None:
            row.revoked_at = now
            row.revoked_reason = RevokeReason.ROTATED
            row.replaced_by_id = new_row.id
        await self.session.commit()
        return tokens

    # ---------------- logout ----------------

    async def logout(self, raw_token: str | None, actor: Actor) -> None:
        if not raw_token:
            return
        row = (
            await self.session.execute(
                select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw_token))
            )
        ).scalar_one_or_none()
        if row is None:
            return
        await self._revoke_family(row.family_id, RevokeReason.LOGOUT)
        set_actor(self.session, Actor(row.user_id, None, actor.ip, actor.user_agent))
        record(self.session, AuditAction.LOGOUT, "users", row.user_id)
        await self.session.commit()

    # ---------------- password ----------------

    async def change_password(
        self, user: User, current: str, new: str, actor: Actor
    ) -> IssuedTokens:
        ok, _ = verify_password(user.password_hash, current)
        if not ok:
            raise ValidationFailed(
                "Current password is incorrect", code=ErrorCode.PASSWORD_INCORRECT
            )
        if current == new:
            raise ValidationFailed(
                "New password must differ from the current one", code=ErrorCode.PASSWORD_TOO_WEAK
            )
        validate_password_strength(new, email=user.email)
        user.password_hash = hash_password(new)
        user.password_changed_at = utcnow()
        user.must_change_password = False
        await self.revoke_all(user.id, RevokeReason.PASSWORD_CHANGED)
        tokens, _ = await self._issue(user, actor)
        await self.session.commit()
        return tokens


def ensure_csrf_header(value: str | None) -> None:
    """Cookie-authenticated endpoints require a custom header. Browsers can't add one to a
    cross-site form post without a CORS preflight, which our CORS policy rejects."""
    if value != CSRF_HEADER_VALUE:
        raise PermissionDenied("Missing CSRF header", code=ErrorCode.CSRF_HEADER_MISSING)


CSRF_HEADER = "X-Requested-With"
CSRF_HEADER_VALUE = "eshbelia"
