from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.core.config import Settings, get_settings
from app.modules.health.schemas import HealthReport, LivenessReport
from app.modules.health.service import HealthService

router = APIRouter(tags=["health"])


def get_health_service(settings: Annotated[Settings, Depends(get_settings)]) -> HealthService:
    return HealthService(settings)


@router.get(
    "/health",
    response_model=HealthReport,
    summary="Readiness: API plus database and Redis",
    responses={503: {"model": HealthReport, "description": "A dependency is failing"}},
)
async def health(
    response: Response,
    service: Annotated[HealthService, Depends(get_health_service)],
) -> HealthReport:
    report = await service.report()
    if report.status != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    response.headers["Cache-Control"] = "no-store"
    return report


@router.get("/health/live", response_model=LivenessReport, summary="Liveness: process is up")
async def live() -> LivenessReport:
    return LivenessReport()
