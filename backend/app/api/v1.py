"""Version 1 API. Module routers are mounted here as phases land."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.config import get_settings
from app.core.rate_limit import global_rate_limit
from app.modules.activities.router import activities_router
from app.modules.audit.router import router as audit_router
from app.modules.auth.router import router as auth_router
from app.modules.brokers.router import (
    agents_router,
    commissions_router,
    companies_router,
    contract_commission_router,
    portal_router,
    rules_router,
)
from app.modules.contacts.router import router as contacts_router
from app.modules.documents.router import documents_router
from app.modules.finance.router import (
    charges_router,
    collections_router,
    contract_finance_router,
    finance_links_router,
    payments_router,
    plans_router,
)
from app.modules.inventory.router import (
    land_owners_router,
    price_lists_router,
    projects_router,
    units_router,
)
from app.modules.leads.router import api_clients_router, leads_router, public_router
from app.modules.lifecycle.router import (
    cancellations_router,
    contract_lifecycle_router,
    reasons_router,
    transfers_router,
)
from app.modules.notifications.router import router as notifications_router
from app.modules.pipeline.router import pipeline_router, visits_router
from app.modules.reports.router import router as reports_router
from app.modules.sales.router import (
    approvals_router,
    contracts_router,
    holds_router,
    reservations_router,
    sales_links_router,
)
from app.modules.settings.router import project_settings_router
from app.modules.settings.router import router as settings_router
from app.modules.users.router import teams_router, users_router


class MetaInfo(BaseModel):
    name: str
    version: str
    default_locale: str
    locales: list[str]
    currency: str
    timezone: str


api_router = APIRouter(prefix="/api/v1", dependencies=[Depends(global_rate_limit)])


@api_router.get("/meta", response_model=MetaInfo, tags=["meta"], summary="Public app metadata")
async def meta() -> MetaInfo:
    settings = get_settings()
    return MetaInfo(
        name=settings.app_name,
        version=settings.app_version,
        default_locale=settings.app_default_locale,
        locales=["ar", "en"],
        currency=settings.app_currency,
        timezone=settings.app_timezone,
    )


for module_router in (
    auth_router,
    users_router,
    teams_router,
    settings_router,
    audit_router,
    projects_router,
    units_router,
    price_lists_router,
    land_owners_router,
    contacts_router,
    leads_router,
    public_router,
    api_clients_router,
    pipeline_router,
    visits_router,
    activities_router,
    holds_router,
    reservations_router,
    contracts_router,
    approvals_router,
    sales_links_router,
    documents_router,
    project_settings_router,
    plans_router,
    contract_finance_router,
    payments_router,
    charges_router,
    collections_router,
    finance_links_router,
    companies_router,
    agents_router,
    rules_router,
    commissions_router,
    contract_commission_router,
    portal_router,
    reasons_router,
    cancellations_router,
    transfers_router,
    contract_lifecycle_router,
    notifications_router,
    reports_router,
):
    api_router.include_router(module_router)
