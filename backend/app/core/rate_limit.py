"""Redis fixed-window rate limiting.

- Global: every /api/v1 request, keyed by user (from the access token) or client IP.
- Login: per IP, plus failed attempts per email (cleared on success).

If Redis is unavailable the limiter fails *open* and logs a warning: a cache outage should
not lock every user out of the CRM. Login brute force stays bounded by argon2's cost.
A circuit breaker then skips Redis for a few seconds, so an outage doesn't add a connect
timeout to every request.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request, Response
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import Settings, get_settings
from app.core.errors import RateLimited
from app.core.logging import get_logger
from app.core.redis import redis_dependency
from app.core.security import decode_access_token

log = get_logger(__name__)


BREAKER_COOLDOWN_SECONDS = 5.0


class CircuitBreaker:
    """After a Redis failure, stop calling Redis for ``cooldown`` seconds."""

    def __init__(self, cooldown: float = BREAKER_COOLDOWN_SECONDS) -> None:
        self.cooldown = cooldown
        self._open_until = 0.0

    def allow(self) -> bool:
        return time.monotonic() >= self._open_until

    def trip(self, key: str, exc: Exception) -> None:
        if self.allow():  # one warning per outage window, not one per request
            log.warning(
                "rate_limit_unavailable",
                key=key,
                error=type(exc).__name__,
                retry_in_s=self.cooldown,
            )
        self._open_until = time.monotonic() + self.cooldown


_BREAKER = CircuitBreaker()


@dataclass(frozen=True, slots=True)
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    reset_seconds: int


class RateLimiter:
    def __init__(
        self, redis: Redis, prefix: str = "rl", breaker: CircuitBreaker | None = None
    ) -> None:
        self._redis = redis
        self._prefix = prefix
        self._breaker = breaker or _BREAKER

    def _key(self, key: str, window: int, now: float) -> tuple[str, int]:
        bucket = int(now // window)
        reset = int((bucket + 1) * window - now) or 1
        return f"{self._prefix}:{key}:{window}:{bucket}", reset

    async def hit(self, key: str, *, limit: int, window: int) -> RateLimitResult:
        """Count one request; ``allowed`` is False once ``limit`` is exceeded."""
        now = time.time()
        redis_key, reset = self._key(key, window, now)
        if not self._breaker.allow():
            return RateLimitResult(True, limit, limit, reset)
        try:
            async with self._redis.pipeline(transaction=True) as pipe:
                pipe.incr(redis_key)
                pipe.expire(redis_key, window + 1)
                count, _ = await pipe.execute()
        except RedisError as exc:
            self._breaker.trip(key, exc)
            return RateLimitResult(True, limit, limit, reset)
        count = int(count)
        return RateLimitResult(count <= limit, limit, max(0, limit - count), reset)

    async def peek(self, key: str, *, limit: int, window: int) -> RateLimitResult:
        """Read the counter without incrementing it."""
        now = time.time()
        redis_key, reset = self._key(key, window, now)
        if not self._breaker.allow():
            return RateLimitResult(True, limit, limit, reset)
        try:
            raw = await self._redis.get(redis_key)
        except RedisError as exc:
            self._breaker.trip(key, exc)
            return RateLimitResult(True, limit, limit, reset)
        count = int(raw or 0)
        return RateLimitResult(count < limit, limit, max(0, limit - count), reset)

    async def reset(self, key: str, *, window: int) -> None:
        redis_key, _ = self._key(key, window, time.time())
        if not self._breaker.allow():
            return
        try:
            await self._redis.delete(redis_key)
        except RedisError as exc:
            self._breaker.trip(key, exc)


def get_rate_limiter(redis: Annotated[Redis, Depends(redis_dependency)]) -> RateLimiter:
    return RateLimiter(redis)


def client_ip(request: Request) -> str:
    # uvicorn --proxy-headers resolves X-Forwarded-For into request.client.
    return request.client.host if request.client else "unknown"


def apply_headers(response: Response, result: RateLimitResult) -> None:
    response.headers["X-RateLimit-Limit"] = str(result.limit)
    response.headers["X-RateLimit-Remaining"] = str(result.remaining)
    response.headers["X-RateLimit-Reset"] = str(result.reset_seconds)


def too_many(result: RateLimitResult, detail: str = "Too many requests") -> RateLimited:
    return RateLimited(
        detail,
        extra={"retry_after": result.reset_seconds},
        headers={"Retry-After": str(result.reset_seconds)},
    )


# Global budget per minute.
AUTHENTICATED_PER_MINUTE = 600
ANONYMOUS_PER_MINUTE = 120


async def global_rate_limit(
    request: Request,
    response: Response,
    limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    key, limit = f"ip:{client_ip(request)}", ANONYMOUS_PER_MINUTE
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        try:
            claims = decode_access_token(auth[7:], settings)
            key, limit = f"user:{claims.user_id}", AUTHENTICATED_PER_MINUTE
        except Exception:  # noqa: BLE001 - invalid tokens are rejected later by auth
            log.debug("rate_limit_unparsed_token")
    result = await limiter.hit(f"global:{key}", limit=limit, window=60)
    apply_headers(response, result)
    if not result.allowed:
        raise too_many(result)
