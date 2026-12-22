from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

CheckStatus = Literal["ok", "fail"]


class DependencyCheck(BaseModel):
    status: CheckStatus
    latency_ms: float
    error: str | None = None


class HealthReport(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    environment: str
    time: datetime
    checks: dict[str, DependencyCheck]


class LivenessReport(BaseModel):
    status: Literal["ok"] = "ok"
