"""API keys for the public lead capture API.

- Key format ``esk_<8 hex prefix>_<43 url-safe chars>``: 256 bits of randomness, so a plain
  SHA-256 is enough to store it (no slow hash needed, and verification stays fast).
- Signed clients also send ``X-Eshbelia-Timestamp`` (unix seconds) and
  ``X-Eshbelia-Signature: sha256=<hex HMAC-SHA256(secret, "<timestamp>." + raw body)>``.
  A timestamp more than five minutes away is refused, so a captured request can't be
  replayed later.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.crypto import decrypt, encrypt
from app.core.editing import soft_delete
from app.core.errors import ErrorCode, NotFound, Unauthenticated
from app.modules.integrations.models import ApiClient
from app.modules.leads.schemas import ApiClientCreate, ApiClientCreated, ApiClientOut

KEY_PREFIX = "esk"
SCOPE_CAPTURE = "leads:capture"
HMAC_PURPOSE = "api_clients.hmac_secret"
SIGNATURE_TOLERANCE_SECONDS = 300


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def generate_key() -> tuple[str, str]:
    """(prefix, full key)."""
    prefix = secrets.token_hex(4)
    return prefix, f"{KEY_PREFIX}_{prefix}_{secrets.token_urlsafe(32)}"


def _prefix_of(key: str) -> str | None:
    parts = key.split("_", 2)
    if len(parts) != 3 or parts[0] != KEY_PREFIX or len(parts[1]) != 8:
        return None
    return parts[1]


def sign(secret: str, timestamp: str, body: bytes) -> str:
    digest = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256)
    return f"sha256={digest.hexdigest()}"


def _invalid_key() -> Unauthenticated:
    return Unauthenticated(
        "Invalid or revoked API key",
        code=ErrorCode.API_KEY_INVALID,
        headers={"WWW-Authenticate": 'ApiKey realm="capture"'},
    )


def verify_signature(
    client: ApiClient,
    body: bytes,
    timestamp: str | None,
    signature: str | None,
    *,
    now: float,
) -> None:
    if client.hmac_secret_enc is None:
        return
    bad = Unauthenticated("Missing or invalid request signature", code=ErrorCode.SIGNATURE_INVALID)
    if not timestamp or not signature:
        raise bad
    try:
        sent_at = int(timestamp)
    except ValueError as exc:
        raise bad from exc
    if abs(now - sent_at) > SIGNATURE_TOLERANCE_SECONDS:
        raise bad
    secret = decrypt(client.hmac_secret_enc, purpose=HMAC_PURPOSE)
    if not hmac.compare_digest(sign(secret, timestamp, body), signature.strip()):
        raise bad


async def authenticate(session: AsyncSession, key: str | None, scope: str) -> ApiClient:
    prefix = _prefix_of(key or "")
    if prefix is None or key is None:
        raise _invalid_key()
    client = await session.scalar(select(ApiClient).where(ApiClient.key_prefix == prefix))
    if (
        client is None
        or not client.is_active
        or scope not in client.scopes
        or not hmac.compare_digest(client.key_hash, hash_key(key))
    ):
        raise _invalid_key()
    # A plain UPDATE: last-use stamps are not business changes (no audit row, no version).
    await session.execute(
        update(ApiClient).where(ApiClient.id == client.id).values(last_used_at=utcnow())
    )
    return client


class ApiClientService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list(self) -> list[ApiClientOut]:
        rows = await self.session.scalars(
            select(ApiClient).order_by(ApiClient.revoked_at.is_not(None), ApiClient.created_at)
        )
        return [ApiClientOut.model_validate(row) for row in rows]

    async def create(self, data: ApiClientCreate) -> ApiClientCreated:
        prefix, key = generate_key()
        secret = secrets.token_urlsafe(32) if data.signed else None
        client = ApiClient(
            name=data.name,
            key_prefix=prefix,
            key_hash=hash_key(key),
            hmac_secret_enc=encrypt(secret, purpose=HMAC_PURPOSE) if secret else None,
            scopes=[SCOPE_CAPTURE],
            default_source=data.default_source,
            notes=data.notes,
        )
        self.session.add(client)
        await self.session.flush()
        return ApiClientCreated(
            client=ApiClientOut.model_validate(client), api_key=key, hmac_secret=secret
        )

    async def _get(self, client_id: uuid.UUID) -> ApiClient:
        client = await self.session.scalar(
            select(ApiClient).where(ApiClient.id == client_id).with_for_update()
        )
        if client is None:
            raise NotFound("API client not found", code=ErrorCode.API_CLIENT_NOT_FOUND)
        return client

    async def revoke(self, client_id: uuid.UUID) -> ApiClientOut:
        client = await self._get(client_id)
        if client.revoked_at is None:
            client.revoked_at = utcnow()
            await self.session.flush()
        return ApiClientOut.model_validate(client)

    async def delete(self, client_id: uuid.UUID, actor_id: uuid.UUID) -> None:
        """Remove a revoked client from the list (leads keep pointing at it)."""
        client = await self._get(client_id)
        if client.revoked_at is None:
            client.revoked_at = utcnow()
        soft_delete(client, actor_id)
        await self.session.flush()
