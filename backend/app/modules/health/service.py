"""Readiness checks for the API's hard dependencies (PostgreSQL, Redis)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping

from sqlalchemy import text

from app.core.clock import utcnow
from app.core.config import Settings
from app.core.redis import get_redis
from app.db.session import get_engine
from app.modules.health.schemas import DependencyCheck, HealthReport

Probe = Callable[[], Awaitable[None]]


async def probe_database() -> None:
    async with get_engine().connect() as conn:
        await conn.execute(text("SELECT 1"))


async def probe_redis() -> None:
    await get_redis().ping()


DEFAULT_PROBES: Mapping[str, Probe] = {"database": probe_database, "redis": probe_redis}


class HealthService:
    def __init__(self, settings: Settings, probes: Mapping[str, Probe] | None = None) -> None:
        self._settings = settings
        self._probes = probes if probes is not None else DEFAULT_PROBES

    async def _run(self, probe: Probe) -> DependencyCheck:
        start = time.perf_counter()
        try:
            await asyncio.wait_for(probe(), timeout=self._settings.health_check_timeout_seconds)
        except Exception as exc:  # noqa: BLE001 - a failing dependency must not crash /health
            error = "timeout" if isinstance(exc, TimeoutError) else type(exc).__name__
            return DependencyCheck(status="fail", latency_ms=_ms_since(start), error=error)
        return DependencyCheck(status="ok", latency_ms=_ms_since(start))

    async def report(self) -> HealthReport:
        names = list(self._probes)
        results = await asyncio.gather(*(self._run(self._probes[n]) for n in names))
        checks = dict(zip(names, results, strict=True))
        healthy = all(c.status == "ok" for c in checks.values())
        return HealthReport(
            status="ok" if healthy else "degraded",
            version=self._settings.app_version,
            environment=self._settings.app_env.value,
            time=utcnow(),
            checks=checks,
        )


def _ms_since(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)
