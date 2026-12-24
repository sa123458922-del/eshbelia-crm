"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.api.v1 import api_router
from app.core.config import Settings, get_settings
from app.core.errors import Problem, register_error_handlers
from app.core.logging import configure_logging, get_logger
from app.core.middleware import (
    REQUEST_ID_HEADER,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
)
from app.core.redis import close_redis
from app.db import models as _models  # noqa: F401  - configure every mapper up front
from app.db.session import dispose_engine
from app.modules.health.router import router as health_router

log = get_logger(__name__)

OPENAPI_TAGS = [
    {"name": "health", "description": "Liveness and readiness probes."},
    {"name": "meta", "description": "Public application metadata."},
    {"name": "auth", "description": "Sign-in, token refresh (rotating cookie), profile."},
    {"name": "users", "description": "Staff accounts and roles."},
    {"name": "teams", "description": "Sales teams (round-robin pools)."},
    {"name": "settings", "description": "Business settings (typed, audited)."},
    {"name": "audit", "description": "Who changed what, when (append-only)."},
    {"name": "projects", "description": "Projects, plots, partners, buildings, floors, grid."},
    {"name": "units", "description": "Units, search, owner shares."},
    {"name": "price-lists", "description": "Versioned price lists: draft, generate, activate."},
    {"name": "land-owners", "description": "Land owners (partners); national IDs encrypted."},
    {"name": "contacts", "description": "Contacts, phones, duplicates, shared numbers, merge."},
    {"name": "leads", "description": "Leads: create, route, score, assign, search."},
    {"name": "public", "description": "Lead capture for websites, ads and bots (API key)."},
    {"name": "api-clients", "description": "API keys for the public lead capture API."},
    {"name": "pipeline", "description": "Kanban board, stage changes, lost reasons."},
    {"name": "site-visits", "description": "Site visits: schedule, complete, no-show, cancel."},
    {"name": "activities", "description": "Calls, messages, meetings, notes, tasks; timelines."},
    {"name": "holds", "description": "Short unit holds while a client decides."},
    {"name": "reservations", "description": "Reservations with a deposit and an expiry."},
    {"name": "contracts", "description": "Contracts, parties, discounts, signing."},
    {"name": "sales", "description": "Shared sales lookups."},
    {"name": "approvals", "description": "Approval inbox: discounts, cancellations, transfers."},
    {"name": "documents", "description": "Uploaded contracts, receipts and IDs."},
    {"name": "payment plans", "description": "Plan templates and installment schedules."},
    {"name": "payments", "description": "Receipts, cheques, refunds, reversals."},
    {"name": "finance", "description": "Collections, late penalties, waivers, statements."},
    {"name": "brokers", "description": "Broker companies and their agents."},
    {"name": "commissions", "description": "Commission rules and commissions."},
    {"name": "broker portal", "description": "What a broker login sees and can do."},
    {"name": "contract lifecycle", "description": "Cancellation, refunds, transfer, handover."},
    {"name": "notifications", "description": "The bell, read state and preferences."},
    {"name": "reports", "description": "Dashboards and Excel exports."},
]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, json=settings.log_json)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        log.info("startup", env=settings.app_env.value, version=settings.app_version)
        yield
        await dispose_engine()
        await close_redis()
        log.info("shutdown")

    app = FastAPI(
        title=f"{settings.app_name} API",
        version=settings.app_version,
        description=(
            "Eshbelia Real Estate Development CRM. All errors use RFC 7807 "
            "`application/problem+json` with a stable `code`."
        ),
        openapi_tags=OPENAPI_TAGS,
        responses={
            422: {"model": Problem, "description": "Validation failed"},
            500: {"model": Problem, "description": "Unexpected error"},
        },
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    # Middleware order: the last added runs first (outermost).
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(SecurityHeadersMiddleware, hsts=settings.is_production)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[REQUEST_ID_HEADER, "Content-Disposition"],
    )
    app.add_middleware(RequestContextMiddleware)

    register_error_handlers(app)
    app.include_router(health_router)
    app.include_router(api_router)
    return app


app = create_app()
