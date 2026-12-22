from __future__ import annotations

from collections.abc import Sequence
from unittest.mock import AsyncMock, MagicMock

import pytest
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import Column, Integer, MetaData, String, Table

from app.core.errors import ValidationFailed
from app.core.pagination import PageParams, Sorter, make_page
from app.core.permissions import Role
from app.core.rate_limit import CircuitBreaker, RateLimiter
from app.modules.settings.registry import SETTINGS, DiscountLimits

_t = Table(
    "t", MetaData(), Column("id", Integer), Column("name", String), Column("created_at", Integer)
)
SORTER = Sorter({"name": _t.c.name, "created_at": _t.c.created_at}, "-created_at", _t.c.id)


def _sql(clauses: Sequence[object]) -> list[str]:
    return [str(c) for c in clauses]


class TestSorter:
    def test_default_and_tiebreaker(self) -> None:
        assert _sql(SORTER.parse(None)) == ["t.created_at DESC NULLS LAST", "t.id ASC"]

    def test_multiple_fields(self) -> None:
        assert _sql(SORTER.parse("name,-created_at")) == [
            "t.name ASC NULLS LAST",
            "t.created_at DESC NULLS LAST",
            "t.id ASC",
        ]

    def test_unknown_field_rejected_with_allowed_list(self) -> None:
        with pytest.raises(ValidationFailed) as exc:
            SORTER.parse("password_hash")
        assert exc.value.code == "INVALID_SORT"
        assert exc.value.extra["allowed"] == ["created_at", "name"]

    def test_bad_default_fails_at_import_time(self) -> None:
        with pytest.raises(ValidationFailed):
            Sorter({"name": _t.c.name}, "nope", _t.c.id)


def test_page_math() -> None:
    params = PageParams(page=3, size=10)
    assert params.offset == 20
    page = make_page(["a"], total=21, params=params)
    assert (page.pages, page.total, page.page) == (3, 21, 3)
    assert make_page([], 0, PageParams()).pages == 0


class TestRateLimiter:
    async def test_counts_and_blocks(self, fake_redis: Redis) -> None:
        limiter = RateLimiter(fake_redis)
        results = [await limiter.hit("k", limit=3, window=60) for _ in range(4)]
        assert [r.allowed for r in results] == [True, True, True, False]
        assert results[2].remaining == 0
        assert 0 < results[3].reset_seconds <= 60

    async def test_peek_does_not_count_and_reset_clears(self, fake_redis: Redis) -> None:
        limiter = RateLimiter(fake_redis)
        for _ in range(2):
            await limiter.hit("f", limit=2, window=60)
        assert not (await limiter.peek("f", limit=2, window=60)).allowed
        assert not (await limiter.peek("f", limit=2, window=60)).allowed
        await limiter.reset("f", window=60)
        assert (await limiter.peek("f", limit=2, window=60)).allowed

    async def test_fails_open_when_redis_is_down(self) -> None:
        broken = MagicMock(spec=Redis)
        broken.pipeline.side_effect = RedisConnectionError("down")
        broken.get = AsyncMock(side_effect=RedisConnectionError("down"))
        limiter = RateLimiter(broken, breaker=CircuitBreaker())
        assert (await limiter.hit("x", limit=1, window=60)).allowed
        assert (await limiter.peek("x", limit=1, window=60)).allowed

    async def test_breaker_skips_redis_during_an_outage(self) -> None:
        broken = MagicMock(spec=Redis)
        broken.pipeline.side_effect = RedisConnectionError("down")
        breaker = CircuitBreaker(cooldown=60)
        limiter = RateLimiter(broken, breaker=breaker)
        for _ in range(5):
            assert (await limiter.hit("x", limit=1, window=60)).allowed
        assert broken.pipeline.call_count == 1  # tripped once, then short-circuited
        assert not breaker.allow()

    async def test_breaker_recovers_after_cooldown(self, fake_redis: Redis) -> None:
        breaker = CircuitBreaker(cooldown=0)
        breaker.trip("k", RedisConnectionError("blip"))
        limiter = RateLimiter(fake_redis, breaker=breaker)
        assert (await limiter.hit("k", limit=1, window=60)).remaining == 0


class TestSettingsRegistry:
    def test_every_default_is_valid(self) -> None:
        for definition in SETTINGS.values():
            definition.dump(definition.validate(definition.default))

    def test_discount_limits_per_role(self) -> None:
        limits = DiscountLimits()
        assert str(limits.for_role(Role.SALES_AGENT)) == "2"
        assert str(limits.for_role(Role.FINANCE)) == "0"

    def test_rejects_extra_and_out_of_range(self) -> None:
        d = SETTINGS["discount_limits"]
        with pytest.raises(ValueError, match="validation error"):
            d.validate({"sales_agent": 150})
        with pytest.raises(ValueError, match="validation error"):
            d.validate({"intern": 5})
