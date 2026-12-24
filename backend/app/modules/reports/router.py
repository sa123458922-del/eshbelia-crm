"""Dashboards and Excel exports (PLAN.md §5, phase 10).

Reading needs ``reports:read`` (every staff role); downloading a workbook needs
``reports:export`` (managers, the director, finance, admin) and is written to the audit log.
Figures always follow the caller's data scope.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response

from app.api.deps import Principal, SessionDep, require
from app.core.errors import Problem
from app.core.permissions import Permission
from app.db.audit import record
from app.modules.audit.models import AuditAction
from app.modules.inventory.models import Project
from app.modules.reports import excel
from app.modules.reports.schemas import CollectionsReport, InventoryReport, Overview, SalesReport
from app.modules.reports.service import Filters, ReportService, resolve_period
from app.modules.users.models import Team

router = APIRouter(prefix="/reports", tags=["reports"])

_ERRORS: dict[int | str, dict[str, object]] = {403: {"model": Problem}, 422: {"model": Problem}}
_XLSX: dict[int | str, dict[str, Any]] = {
    **_ERRORS,
    200: {"content": {excel.XLSX: {}}, "description": "An Excel workbook"},
}

CanRead = Annotated[Principal, Depends(require(Permission.REPORTS_READ))]
CanExport = Annotated[Principal, Depends(require(Permission.REPORTS_EXPORT))]
DateFrom = Annotated[date | None, Query(description="First day (Cairo); default 11 months back")]
DateTo = Annotated[date | None, Query(description="Last day (Cairo); default today")]
ProjectId = Annotated[uuid.UUID | None, Query()]
TeamId = Annotated[uuid.UUID | None, Query(description="Leads of this team only")]
Lang = Annotated[Literal["ar", "en"], Query(description="Language of the workbook")]


def _service(session: SessionDep) -> ReportService:
    return ReportService(session)


Reports = Annotated[ReportService, Depends(_service)]


def _filters(
    date_from: date | None,
    date_to: date | None,
    project_id: uuid.UUID | None,
    team_id: uuid.UUID | None,
) -> Filters:
    start, end = resolve_period(date_from, date_to)
    return Filters(start, end, project_id, team_id)


@router.get("/overview", response_model=Overview, responses=_ERRORS, summary="Home page figures")
async def overview(principal: CanRead, service: Reports) -> Overview:
    return await service.overview(principal)


@router.get("/sales", response_model=SalesReport, responses=_ERRORS, summary="Sales report")
async def sales(
    principal: CanRead,
    service: Reports,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    project_id: ProjectId = None,
    team_id: TeamId = None,
) -> SalesReport:
    return await service.sales(principal, _filters(date_from, date_to, project_id, team_id))


@router.get(
    "/inventory", response_model=InventoryReport, responses=_ERRORS, summary="Inventory report"
)
async def inventory(_: CanRead, service: Reports, project_id: ProjectId = None) -> InventoryReport:
    return await service.inventory(project_id)


@router.get(
    "/collections",
    response_model=CollectionsReport,
    responses=_ERRORS,
    summary="Collections report",
)
async def collections(
    principal: CanRead, service: Reports, project_id: ProjectId = None
) -> CollectionsReport:
    return await service.collections(principal, project_id)


# ---------------------------------------------------------------- Excel


async def _describe(
    service: ReportService,
    lang: Literal["ar", "en"],
    project_id: uuid.UUID | None,
    team_id: uuid.UUID | None = None,
) -> str | None:
    """The filters, in words, for the workbook's subtitle."""
    parts: list[str] = []
    if project_id is not None and (project := await service.session.get(Project, project_id)):
        label = ("المشروع", "Project")
        parts.append(
            f"{excel.tr(label, lang)}: {excel.name(project.name_ar, project.name_en, lang)}"
        )
    if team_id is not None and (team := await service.session.get(Team, team_id)):
        label = ("الفريق", "Team")
        parts.append(f"{excel.tr(label, lang)}: {excel.name(team.name_ar, team.name_en, lang)}")
    return " · ".join(parts) or None


async def _download(
    service: ReportService,
    report: str,
    content: bytes,
    lang: Literal["ar", "en"],
    filters: dict[str, Any],
) -> Response:
    record(
        service.session,
        AuditAction.EXPORT,
        "reports",
        None,
        after={
            "report": report,
            "lang": lang,
            **{k: v for k, v in filters.items() if v is not None},
        },
    )
    await service.session.commit()
    return Response(
        content,
        media_type=excel.XLSX,
        headers={
            "Content-Disposition": f'attachment; filename="{excel.filename(report, lang)}"',
            "Cache-Control": "no-store",
        },
    )


@router.get(
    "/sales.xlsx", response_class=Response, responses=_XLSX, summary="Sales report as Excel"
)
async def sales_xlsx(
    principal: CanExport,
    service: Reports,
    lang: Lang = "ar",
    date_from: DateFrom = None,
    date_to: DateTo = None,
    project_id: ProjectId = None,
    team_id: TeamId = None,
) -> Response:
    f = _filters(date_from, date_to, project_id, team_id)
    report = await service.sales(principal, f)
    lines = await service.contract_lines(principal, f)
    content = excel.sales_workbook(
        report, lines, lang, await _describe(service, lang, project_id, team_id)
    )
    return await _download(
        service,
        "sales",
        content,
        lang,
        {
            "date_from": f.date_from,
            "date_to": f.date_to,
            "project_id": project_id,
            "team_id": team_id,
        },
    )


@router.get(
    "/inventory.xlsx",
    response_class=Response,
    responses=_XLSX,
    summary="Inventory report as Excel",
)
async def inventory_xlsx(
    _: CanExport, service: Reports, lang: Lang = "ar", project_id: ProjectId = None
) -> Response:
    report = await service.inventory(project_id)
    units = await service.available_units(project_id)
    content = excel.inventory_workbook(
        report, units, lang, await _describe(service, lang, project_id)
    )
    return await _download(service, "inventory", content, lang, {"project_id": project_id})


@router.get(
    "/collections.xlsx",
    response_class=Response,
    responses=_XLSX,
    summary="Collections report as Excel",
)
async def collections_xlsx(
    principal: CanExport, service: Reports, lang: Lang = "ar", project_id: ProjectId = None
) -> Response:
    # Every overdue contract, not just the dashboard's top ones.
    report = await service.collections(principal, project_id, top=10_000)
    content = excel.collections_workbook(report, lang, await _describe(service, lang, project_id))
    return await _download(service, "collections", content, lang, {"project_id": project_id})
