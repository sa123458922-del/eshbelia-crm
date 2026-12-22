"""Password hashing (argon2id), access tokens (JWT) and refresh-token primitives."""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.clock import utcnow
from app.core.config import Settings
from app.core.errors import ErrorCode, Unauthenticated, ValidationFailed

JWT_ALGORITHM = "HS256"
JWT_ISSUER = "eshbelia-crm"
JWT_AUDIENCE = "eshbelia-api"
ACCESS_TOKEN_TYPE = "access"  # noqa: S105 - token type label, not a secret

MIN_PASSWORD_LENGTH = 10

_hasher = PasswordHasher()
# Verified against when the email is unknown, so response time doesn't reveal which
# emails exist.
_DUMMY_HASH = _hasher.hash("timing-equaliser-not-a-real-password")


# ---------------- passwords ----------------


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> tuple[bool, bool]:
    """Return (matches, needs_rehash)."""
    try:
        _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False, False
    if password_hash is None:
        return False, False
    return True, _hasher.check_needs_rehash(password_hash)


def validate_password_strength(password: str, *, email: str | None = None) -> None:
    problems: list[str] = []
    if len(password) < MIN_PASSWORD_LENGTH:
        problems.append(f"at least {MIN_PASSWORD_LENGTH} characters")
    if not re.search(r"[A-Za-z؀-ۿ]", password):
        problems.append("a letter")
    if not re.search(r"\d", password):
        problems.append("a digit")
    if email and password.strip().lower() == email.strip().lower():
        problems.append("must differ from the email")
    if problems:
        raise ValidationFailed(
            "Password needs: " + ", ".join(problems),
            code=ErrorCode.PASSWORD_TOO_WEAK,
            extra={"min_length": MIN_PASSWORD_LENGTH},
        )


# ---------------- access tokens ----------------


@dataclass(frozen=True, slots=True)
class AccessClaims:
    user_id: uuid.UUID
    role: str
    token_id: str
    expires_at: datetime


def create_access_token(
    *, user_id: uuid.UUID, role: str, settings: Settings, now: datetime | None = None
) -> tuple[str, datetime]:
    issued = now or utcnow()
    expires = issued + timedelta(minutes=settings.access_token_ttl_minutes)
    payload = {
        "sub": str(user_id),
        "role": role,
        "typ": ACCESS_TOKEN_TYPE,
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "iat": int(issued.timestamp()),
        "nbf": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(payload, settings.secret_key.get_secret_value(), algorithm=JWT_ALGORITHM)
    return token, expires


def decode_access_token(token: str, settings: Settings) -> AccessClaims:
    try:
        payload = jwt.decode(
            token,
            settings.secret_key.get_secret_value(),
            algorithms=[JWT_ALGORITHM],
            audience=JWT_AUDIENCE,
            issuer=JWT_ISSUER,
            options={"require": ["exp", "iat", "sub", "typ", "jti"]},
            leeway=5,
        )
    except jwt.ExpiredSignatureError as exc:
        raise Unauthenticated("Access token expired", code=ErrorCode.TOKEN_EXPIRED) from exc
    except jwt.PyJWTError as exc:
        raise Unauthenticated("Invalid access token", code=ErrorCode.TOKEN_INVALID) from exc
    if payload.get("typ") != ACCESS_TOKEN_TYPE:
        raise Unauthenticated("Invalid access token", code=ErrorCode.TOKEN_INVALID)
    try:
        user_id = uuid.UUID(payload["sub"])
    except (ValueError, TypeError) as exc:
        raise Unauthenticated("Invalid access token", code=ErrorCode.TOKEN_INVALID) from exc
    return AccessClaims(
        user_id=user_id,
        role=str(payload.get("role", "")),
        token_id=str(payload["jti"]),
        expires_at=datetime.fromtimestamp(payload["exp"], tz=utcnow().tzinfo),
    )


# ---------------- refresh tokens ----------------


def generate_refresh_token() -> str:
    """Opaque, high-entropy token. Only its SHA-256 is stored."""
    return secrets.token_urlsafe(48)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
