"""Consistent error format: RFC 7807 ``application/problem+json``.

Every error response looks like::

    {
      "type": "https://errors.eshbelia.local/unit-not-available",
      "title": "Unit is not available",
      "status": 409,
      "code": "UNIT_NOT_AVAILABLE",
      "detail": "Unit A-0304 is already reserved.",
      "instance": "/api/v1/units/…/reserve",
      "request_id": "4c0d…",
      "errors": [{"field": "body.deposit_amount", "message": "…", "code": "greater_than"}]
    }

``code`` is stable and machine-readable; the frontend translates it (ar/en).
``detail`` is a human-readable English hint for logs and developers.
"""

from __future__ import annotations

from enum import StrEnum
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.context import get_request_id
from app.core.logging import get_logger

PROBLEM_JSON = "application/problem+json"
ERROR_TYPE_BASE = "https://errors.eshbelia.local/"

log = get_logger(__name__)


class ErrorCode(StrEnum):
    # Generic
    BAD_REQUEST = "BAD_REQUEST"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    UNAUTHENTICATED = "UNAUTHENTICATED"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    CONFLICT = "CONFLICT"
    RATE_LIMITED = "RATE_LIMITED"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    INVALID_SORT = "INVALID_SORT"
    VERSION_CONFLICT = "VERSION_CONFLICT"

    # Auth
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    ACCOUNT_DISABLED = "ACCOUNT_DISABLED"
    TOKEN_INVALID = "TOKEN_INVALID"
    TOKEN_EXPIRED = "TOKEN_EXPIRED"
    REFRESH_INVALID = "REFRESH_INVALID"
    REFRESH_REUSED = "REFRESH_REUSED"
    CSRF_HEADER_MISSING = "CSRF_HEADER_MISSING"
    PASSWORD_TOO_WEAK = "PASSWORD_TOO_WEAK"
    PASSWORD_INCORRECT = "PASSWORD_INCORRECT"
    PASSWORD_CHANGE_REQUIRED = "PASSWORD_CHANGE_REQUIRED"

    # Users / teams / settings
    USER_NOT_FOUND = "USER_NOT_FOUND"
    EMAIL_TAKEN = "EMAIL_TAKEN"
    PHONE_INVALID = "PHONE_INVALID"
    LAST_ADMIN = "LAST_ADMIN"
    CANNOT_MODIFY_SELF = "CANNOT_MODIFY_SELF"
    TEAM_NOT_FOUND = "TEAM_NOT_FOUND"
    TEAM_HAS_MEMBERS = "TEAM_HAS_MEMBERS"
    TEAM_LEADER_ROLE_INVALID = "TEAM_LEADER_ROLE_INVALID"
    SETTING_UNKNOWN = "SETTING_UNKNOWN"
    SETTING_INVALID = "SETTING_INVALID"
    # Inventory (phase 2)
    PROJECT_NOT_FOUND = "PROJECT_NOT_FOUND"
    LAND_OWNER_NOT_FOUND = "LAND_OWNER_NOT_FOUND"
    PLOT_NOT_FOUND = "PLOT_NOT_FOUND"
    PARTNERSHIP_NOT_FOUND = "PARTNERSHIP_NOT_FOUND"
    BUILDING_NOT_FOUND = "BUILDING_NOT_FOUND"
    FLOOR_NOT_FOUND = "FLOOR_NOT_FOUND"
    UNIT_NOT_FOUND = "UNIT_NOT_FOUND"
    PRICE_LIST_NOT_FOUND = "PRICE_LIST_NOT_FOUND"
    CODE_TAKEN = "CODE_TAKEN"
    IN_USE = "IN_USE"
    FLOOR_HAS_UNITS = "FLOOR_HAS_UNITS"
    FLOOR_NOT_IN_BUILDING = "FLOOR_NOT_IN_BUILDING"
    UNIT_LOCKED = "UNIT_LOCKED"
    UNIT_NOT_AVAILABLE = "UNIT_NOT_AVAILABLE"
    UNIT_NOT_OWNER_SHARE = "UNIT_NOT_OWNER_SHARE"
    OWNER_NOT_PARTNER = "OWNER_NOT_PARTNER"
    PARTNER_SHARES_EXCEED = "PARTNER_SHARES_EXCEED"
    PLOT_HAS_PARTNERS = "PLOT_HAS_PARTNERS"
    PRICE_LIST_NOT_DRAFT = "PRICE_LIST_NOT_DRAFT"
    PRICE_LIST_NO_RULES = "PRICE_LIST_NO_RULES"
    PRICE_LIST_INCOMPLETE = "PRICE_LIST_INCOMPLETE"
    PRICE_NOT_POSITIVE = "PRICE_NOT_POSITIVE"
    # Contacts & leads (phase 3)
    CONTACT_NOT_FOUND = "CONTACT_NOT_FOUND"
    CONTACT_PHONE_EXISTS = "CONTACT_PHONE_EXISTS"
    CONTACT_HAS_LEADS = "CONTACT_HAS_LEADS"
    CONTACT_MERGE_SELF = "CONTACT_MERGE_SELF"
    PHONE_NOT_FOUND = "PHONE_NOT_FOUND"
    PHONE_DUPLICATED = "PHONE_DUPLICATED"
    PHONE_SHARED_IN_USE = "PHONE_SHARED_IN_USE"
    LAST_PHONE = "LAST_PHONE"
    LEAD_NOT_FOUND = "LEAD_NOT_FOUND"
    OPEN_LEAD_EXISTS = "OPEN_LEAD_EXISTS"
    ASSIGNEE_INVALID = "ASSIGNEE_INVALID"
    API_CLIENT_NOT_FOUND = "API_CLIENT_NOT_FOUND"
    API_KEY_INVALID = "API_KEY_INVALID"
    SIGNATURE_INVALID = "SIGNATURE_INVALID"
    # Pipeline & activities (phase 4)
    STAGE_SYSTEM_MANAGED = "STAGE_SYSTEM_MANAGED"
    LEAD_CLOSED = "LEAD_CLOSED"
    LOST_REASON_REQUIRED = "LOST_REASON_REQUIRED"
    LOST_REASON_INVALID = "LOST_REASON_INVALID"
    LOST_REASON_NOT_FOUND = "LOST_REASON_NOT_FOUND"
    VISIT_NOT_FOUND = "VISIT_NOT_FOUND"
    VISIT_ALREADY_SCHEDULED = "VISIT_ALREADY_SCHEDULED"
    VISIT_NOT_SCHEDULED = "VISIT_NOT_SCHEDULED"
    VISIT_IN_PAST = "VISIT_IN_PAST"
    VISIT_NOT_DUE = "VISIT_NOT_DUE"
    VISIT_AGENT_BUSY = "VISIT_AGENT_BUSY"
    ACTIVITY_NOT_FOUND = "ACTIVITY_NOT_FOUND"
    ACTIVITY_READ_ONLY = "ACTIVITY_READ_ONLY"
    ACTIVITY_IN_FUTURE = "ACTIVITY_IN_FUTURE"
    # Holds, reservations, contracts, documents (phase 5)
    UNIT_NOT_PRICED = "UNIT_NOT_PRICED"
    LEAD_HAS_SALE = "LEAD_HAS_SALE"
    HOLD_NOT_FOUND = "HOLD_NOT_FOUND"
    HOLD_NOT_ACTIVE = "HOLD_NOT_ACTIVE"
    RESERVATION_NOT_FOUND = "RESERVATION_NOT_FOUND"
    RESERVATION_NOT_ACTIVE = "RESERVATION_NOT_ACTIVE"
    CONTRACT_NOT_FOUND = "CONTRACT_NOT_FOUND"
    CONTRACT_NOT_DRAFT = "CONTRACT_NOT_DRAFT"
    DISCOUNT_NOT_APPROVED = "DISCOUNT_NOT_APPROVED"
    PARTY_SHARES_INVALID = "PARTY_SHARES_INVALID"
    APPROVAL_NOT_FOUND = "APPROVAL_NOT_FOUND"
    APPROVAL_NOT_PENDING = "APPROVAL_NOT_PENDING"
    APPROVAL_OWN_REQUEST = "APPROVAL_OWN_REQUEST"
    APPROVAL_OVER_LIMIT = "APPROVAL_OVER_LIMIT"
    DOCUMENT_NOT_FOUND = "DOCUMENT_NOT_FOUND"
    DOCUMENT_TOO_LARGE = "DOCUMENT_TOO_LARGE"
    DOCUMENT_TYPE_INVALID = "DOCUMENT_TYPE_INVALID"
    DOCUMENT_IN_USE = "DOCUMENT_IN_USE"
    # Payment plans, payments, charges (phase 6)
    PLAN_TEMPLATE_NOT_FOUND = "PLAN_TEMPLATE_NOT_FOUND"
    PLAN_INVALID = "PLAN_INVALID"
    PLAN_REQUIRED = "PLAN_REQUIRED"
    PLAN_OUT_OF_DATE = "PLAN_OUT_OF_DATE"
    PLAN_FROZEN = "PLAN_FROZEN"
    CONTRACT_NOT_SIGNED = "CONTRACT_NOT_SIGNED"
    PAYMENT_NOT_FOUND = "PAYMENT_NOT_FOUND"
    PAYMENT_TOO_LARGE = "PAYMENT_TOO_LARGE"
    PAYMENT_ALREADY_REVERSED = "PAYMENT_ALREADY_REVERSED"
    PAYMENT_NOT_REVERSIBLE = "PAYMENT_NOT_REVERSIBLE"
    CHEQUE_NOT_PENDING = "CHEQUE_NOT_PENDING"
    REFUND_TOO_LARGE = "REFUND_TOO_LARGE"
    REFUND_NOT_ALLOWED = "REFUND_NOT_ALLOWED"
    CHARGE_NOT_FOUND = "CHARGE_NOT_FOUND"
    CHARGE_NOT_OPEN = "CHARGE_NOT_OPEN"
    WAIVE_TOO_LARGE = "WAIVE_TOO_LARGE"
    # Brokers & commissions (phase 7)
    BROKER_COMPANY_NOT_FOUND = "BROKER_COMPANY_NOT_FOUND"
    BROKER_AGENT_NOT_FOUND = "BROKER_AGENT_NOT_FOUND"
    BROKER_NAME_TAKEN = "BROKER_NAME_TAKEN"
    BROKER_REGISTER_TAKEN = "BROKER_REGISTER_TAKEN"
    BROKER_PHONE_TAKEN = "BROKER_PHONE_TAKEN"
    BROKER_SUSPENDED = "BROKER_SUSPENDED"
    BROKER_AGENT_INACTIVE = "BROKER_AGENT_INACTIVE"
    BROKER_AGENT_REQUIRED = "BROKER_AGENT_REQUIRED"
    BROKER_AGENT_HAS_LOGIN = "BROKER_AGENT_HAS_LOGIN"
    BROKER_SOURCE_REQUIRED = "BROKER_SOURCE_REQUIRED"
    BROKER_LOCKED = "BROKER_LOCKED"
    CLIENT_ALREADY_REGISTERED = "CLIENT_ALREADY_REGISTERED"
    COMMISSION_RULE_NOT_FOUND = "COMMISSION_RULE_NOT_FOUND"
    COMMISSION_RULE_OVERLAP = "COMMISSION_RULE_OVERLAP"
    COMMISSION_NOT_FOUND = "COMMISSION_NOT_FOUND"
    COMMISSION_STATUS_INVALID = "COMMISSION_STATUS_INVALID"
    # Contract lifecycle: cancellation, transfer, handover (phase 8)
    CANCELLATION_REASON_NOT_FOUND = "CANCELLATION_REASON_NOT_FOUND"
    CANCELLATION_NOT_FOUND = "CANCELLATION_NOT_FOUND"
    CANCELLATION_NOT_PENDING = "CANCELLATION_NOT_PENDING"
    CONTRACT_CANCELLATION_PENDING = "CONTRACT_CANCELLATION_PENDING"
    CONTRACT_HANDED_OVER = "CONTRACT_HANDED_OVER"
    CHEQUES_PENDING = "CHEQUES_PENDING"
    TRANSFER_NOT_FOUND = "TRANSFER_NOT_FOUND"
    TRANSFER_PENDING = "TRANSFER_PENDING"
    TRANSFER_NOT_PENDING = "TRANSFER_NOT_PENDING"
    TRANSFER_ARREARS = "TRANSFER_ARREARS"
    TRANSFER_SAME_BUYERS = "TRANSFER_SAME_BUYERS"
    TRANSFER_DATE_INVALID = "TRANSFER_DATE_INVALID"
    APPROVAL_KIND_MISMATCH = "APPROVAL_KIND_MISMATCH"
    # Notifications (phase 9)
    NOTIFICATION_NOT_FOUND = "NOTIFICATION_NOT_FOUND"
    NOTIFICATION_KIND_UNAVAILABLE = "NOTIFICATION_KIND_UNAVAILABLE"
    # Reports (phase 10)
    REPORT_PERIOD_INVALID = "REPORT_PERIOD_INVALID"


class FieldError(BaseModel):
    field: str
    message: str
    code: str


class Problem(BaseModel):
    """OpenAPI schema for error responses."""

    type: str
    title: str
    status: int
    code: str
    detail: str | None = None
    instance: str | None = None
    request_id: str | None = None
    errors: list[FieldError] = Field(default_factory=list)


class AppError(Exception):
    """Base class for expected, client-facing errors raised by services."""

    status_code: int = HTTPStatus.BAD_REQUEST
    code: str = ErrorCode.BAD_REQUEST
    title: str = "Bad request"

    def __init__(
        self,
        detail: str | None = None,
        *,
        code: str | None = None,
        title: str | None = None,
        status_code: int | None = None,
        errors: list[FieldError] | None = None,
        extra: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail or self.title)
        self.detail = detail
        if code is not None:
            self.code = code
        if title is not None:
            self.title = title
        if status_code is not None:
            self.status_code = status_code
        self.errors = errors or []
        self.extra = extra or {}
        self.headers = headers


class ValidationFailed(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = ErrorCode.VALIDATION_FAILED
    title = "Validation failed"


class Unauthenticated(AppError):
    status_code = HTTPStatus.UNAUTHORIZED
    code = ErrorCode.UNAUTHENTICATED
    title = "Authentication required"


class PermissionDenied(AppError):
    status_code = HTTPStatus.FORBIDDEN
    code = ErrorCode.PERMISSION_DENIED
    title = "Permission denied"


class NotFound(AppError):
    status_code = HTTPStatus.NOT_FOUND
    code = ErrorCode.NOT_FOUND
    title = "Not found"


class Conflict(AppError):
    status_code = HTTPStatus.CONFLICT
    code = ErrorCode.CONFLICT
    title = "Conflict"


class RateLimited(AppError):
    status_code = HTTPStatus.TOO_MANY_REQUESTS
    code = ErrorCode.RATE_LIMITED
    title = "Too many requests"


class ServiceUnavailable(AppError):
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    code = ErrorCode.SERVICE_UNAVAILABLE
    title = "Service unavailable"


def _slug(code: str) -> str:
    return code.lower().replace("_", "-")


def problem_response(
    request: Request,
    *,
    status: int,
    code: str,
    title: str,
    detail: str | None = None,
    errors: list[FieldError] | None = None,
    extra: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": ERROR_TYPE_BASE + _slug(code),
        "title": title,
        "status": status,
        "code": code,
        "detail": detail,
        "instance": request.url.path,
        "request_id": get_request_id(),
        "errors": [e.model_dump() for e in errors or []],
    }
    if extra:
        # Extension members (RFC 7807 §3.2), e.g. the existing contact on a duplicate phone.
        body.update({k: v for k, v in extra.items() if k not in body})
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON, headers=headers)


_HTTP_STATUS_CODES: dict[int, ErrorCode] = {
    400: ErrorCode.BAD_REQUEST,
    401: ErrorCode.UNAUTHENTICATED,
    403: ErrorCode.PERMISSION_DENIED,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.METHOD_NOT_ALLOWED,
    409: ErrorCode.CONFLICT,
    429: ErrorCode.RATE_LIMITED,
    503: ErrorCode.SERVICE_UNAVAILABLE,
}


def _field_path(loc: tuple[int | str, ...]) -> str:
    return ".".join(str(part) for part in loc)


async def _app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)
    if exc.status_code >= 500:
        log.error("app_error", code=exc.code, detail=exc.detail)
    return problem_response(
        request,
        status=exc.status_code,
        code=exc.code,
        title=exc.title,
        detail=exc.detail,
        errors=exc.errors,
        extra=exc.extra,
        headers=exc.headers,
    )


async def _validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    errors = [
        FieldError(field=_field_path(tuple(err["loc"])), message=err["msg"], code=err["type"])
        for err in exc.errors()
    ]
    return problem_response(
        request,
        status=HTTPStatus.UNPROCESSABLE_ENTITY,
        code=ErrorCode.VALIDATION_FAILED,
        title="Validation failed",
        detail="The request contains invalid fields.",
        errors=errors,
    )


async def _http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    code = _HTTP_STATUS_CODES.get(exc.status_code, ErrorCode.BAD_REQUEST)
    try:
        title = HTTPStatus(exc.status_code).phrase
    except ValueError:
        title = "Error"
    detail = exc.detail if isinstance(exc.detail, str) and exc.detail != title else None
    return problem_response(
        request,
        status=exc.status_code,
        code=code,
        title=title,
        detail=detail,
        headers=getattr(exc, "headers", None),
    )


async def _stale_data_handler(request: Request, exc: Exception) -> JSONResponse:
    return problem_response(
        request,
        status=HTTPStatus.CONFLICT,
        code=ErrorCode.VERSION_CONFLICT,
        title="Conflict",
        detail="This record was changed by someone else. Reload and try again.",
    )


async def _integrity_error_handler(request: Request, exc: Exception) -> JSONResponse:
    # Services check business rules first; this catches races that only the DB can see
    # (two requests inserting the same unique value at once).
    assert isinstance(exc, IntegrityError)
    constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
    log.warning("integrity_error", constraint=constraint)
    if constraint in UNIT_TAKEN_CONSTRAINTS:
        # Two sales raced for one unit past the row lock (it can't, but the DB has the last word).
        return problem_response(
            request,
            status=HTTPStatus.CONFLICT,
            code=ErrorCode.UNIT_NOT_AVAILABLE,
            title="Conflict",
            detail="This unit was just taken by another sale.",
        )
    return problem_response(
        request,
        status=HTTPStatus.CONFLICT,
        code=ErrorCode.CONFLICT,
        title="Conflict",
        detail="The change conflicts with existing data.",
        extra={"constraint": constraint} if constraint else None,
    )


UNIT_TAKEN_CONSTRAINTS = frozenset(
    {
        "pk_unit_occupancy",
        "uq_unit_holds_active_unit",
        "uq_reservations_active_unit",
        "uq_contracts_live_unit",
    }
)


async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    log.exception("unhandled_exception", path=request.url.path, exc_type=type(exc).__name__)
    return problem_response(
        request,
        status=HTTPStatus.INTERNAL_SERVER_ERROR,
        code=ErrorCode.INTERNAL_ERROR,
        title="Internal server error",
        detail="An unexpected error occurred. Quote the request_id when reporting it.",
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)
    app.add_exception_handler(StaleDataError, _stale_data_handler)
    app.add_exception_handler(IntegrityError, _integrity_error_handler)
    app.add_exception_handler(Exception, _unhandled_exception_handler)
