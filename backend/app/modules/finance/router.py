from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import Principal, SessionDep, require
from app.core.clock import utcnow
from app.core.errors import Problem
from app.core.pagination import Page, PageParams, page_params
from app.core.permissions import Permission
from app.db.session import committed
from app.modules.finance import statement_pdf
from app.modules.finance.models import (
    ChequeStatus,
    ContractCharge,
    Installment,
    InstallmentKind,
    InstallmentStatus,
    PaymentKind,
    PaymentMethod,
)
from app.modules.finance.overdue import run_overdue
from app.modules.finance.schemas import (
    ChargeCreate,
    ChargeOut,
    ChargeWaive,
    ChequeAction,
    CollectionRow,
    CollectionsSummary,
    OverdueRunOut,
    PaymentCreate,
    PaymentDetail,
    PaymentOut,
    PaymentReverse,
    PlanPreview,
    PlanPreviewOut,
    PlanSet,
    RefundCreate,
    Statement,
    TemplateCreate,
    TemplateOut,
    TemplatePreview,
    TemplateUpdate,
)
from app.modules.finance.service import FinanceService

plans_router = APIRouter(prefix="/payment-plans", tags=["payment plans"])
contract_finance_router = APIRouter(prefix="/contracts", tags=["finance"])
payments_router = APIRouter(prefix="/payments", tags=["payments"])
charges_router = APIRouter(prefix="/charges", tags=["payments"])
collections_router = APIRouter(prefix="/collections", tags=["payments"])
finance_links_router = APIRouter(tags=["payments"])

_ERRORS: dict[int | str, dict[str, object]] = {
    403: {"model": Problem},
    404: {"model": Problem},
    409: {"model": Problem},
    422: {"model": Problem},
}

CanReadContracts = Annotated[Principal, Depends(require(Permission.CONTRACTS_READ))]
CanManageContracts = Annotated[Principal, Depends(require(Permission.CONTRACTS_MANAGE))]
CanManagePlans = Annotated[Principal, Depends(require(Permission.PLANS_MANAGE))]
CanReadPayments = Annotated[Principal, Depends(require(Permission.PAYMENTS_READ))]
CanRecord = Annotated[Principal, Depends(require(Permission.PAYMENTS_RECORD))]
CanReverse = Annotated[Principal, Depends(require(Permission.PAYMENTS_REVERSE))]
CanWaive = Annotated[Principal, Depends(require(Permission.CHARGES_WAIVE))]
Pagination = Annotated[PageParams, Depends(page_params)]


def _finance(session: SessionDep) -> FinanceService:
    return FinanceService(session)


Finance = Annotated[FinanceService, Depends(_finance)]
LOCKING = (
    " Locks the contract's unit with NOWAIT (like every sale operation): when someone else "
    "is working on it the call answers 409 UNIT_LOCKED at once."
)


# ---------------- plan templates ----------------


@plans_router.get("", response_model=Page[TemplateOut], summary="List payment plan templates")
async def list_templates(
    _: CanReadContracts,
    service: Finance,
    pagination: Pagination,
    project_id: Annotated[
        uuid.UUID | None, Query(description="Plans a contract in this project can use")
    ] = None,
    active: bool | None = None,
    q: str | None = None,
    sort: Annotated[str | None, Query(description="name, created_at")] = None,
) -> Page[TemplateOut]:
    return await service.list_templates(pagination, sort, project_id=project_id, active=active, q=q)


@plans_router.get(
    "/{template_id}", response_model=TemplateOut, responses=_ERRORS, summary="Get a template"
)
async def get_template(
    template_id: uuid.UUID, _: CanReadContracts, service: Finance
) -> TemplateOut:
    return await service.template_detail(template_id)


@plans_router.post(
    "",
    response_model=TemplateOut,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
    summary="Create a payment plan template",
    description="Cash, N equal installments after a down payment, or custom lines (shares of "
    "the net price that add up to 100%). The template is checked by generating a sample "
    "schedule.",
)
async def create_template(body: TemplateCreate, _: CanManagePlans, service: Finance) -> TemplateOut:
    template = await service.create_template(body)
    out = await service.template_detail(template.id)
    return await committed(service.session, out)


@plans_router.patch(
    "/{template_id}",
    response_model=TemplateOut,
    responses=_ERRORS,
    summary="Change a template",
    description="Contracts keep the copy they were made with; changes apply to new plans.",
)
async def update_template(
    template_id: uuid.UUID, body: TemplateUpdate, _: CanManagePlans, service: Finance
) -> TemplateOut:
    await service.update_template(template_id, body)
    out = await service.template_detail(template_id)
    return await committed(service.session, out)


@plans_router.delete(
    "/{template_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_ERRORS,
    summary="Delete a template",
)
async def delete_template(
    template_id: uuid.UUID,
    principal: CanManagePlans,
    service: Finance,
    version: Annotated[int, Query()],
) -> Response:
    await service.delete_template(template_id, version, principal.id)
    await service.session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@plans_router.post(
    "/{template_id}/preview",
    response_model=PlanPreviewOut,
    responses=_ERRORS,
    summary="Preview a template's schedule for a price",
)
async def preview_template(
    template_id: uuid.UUID, body: TemplatePreview, _: CanReadContracts, service: Finance
) -> PlanPreviewOut:
    return await service.preview_template(template_id, body)


# ---------------- a contract's money ----------------


@contract_finance_router.get(
    "/{contract_id}/statement",
    response_model=Statement,
    responses=_ERRORS,
    summary="The contract's statement: plan, installments, payments, charges and totals",
)
async def get_statement(
    contract_id: uuid.UUID, principal: CanReadPayments, service: Finance
) -> Statement:
    return await service.statement(principal, contract_id)


@contract_finance_router.get(
    "/{contract_id}/statement.pdf",
    responses={**_ERRORS, 200: {"content": {"application/pdf": {}}}},
    response_class=Response,
    summary="Download the client statement as a PDF",
)
async def get_statement_pdf(
    contract_id: uuid.UUID,
    principal: CanReadPayments,
    service: Finance,
    lang: Literal["ar", "en"] = "ar",
) -> Response:
    statement = await service.statement(principal, contract_id)
    pdf = statement_pdf.render(statement, lang)
    name = f"{statement.contract_number}-statement.pdf"
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@contract_finance_router.post(
    "/{contract_id}/payment-plan/preview",
    response_model=PlanPreviewOut,
    responses=_ERRORS,
    summary="Preview a template's schedule for this contract",
)
async def preview_plan(
    contract_id: uuid.UUID, body: PlanPreview, principal: CanReadContracts, service: Finance
) -> PlanPreviewOut:
    return await service.preview_plan(principal, contract_id, body)


@contract_finance_router.put(
    "/{contract_id}/payment-plan",
    response_model=Statement,
    responses=_ERRORS,
    summary="Set the contract's payment plan (unsigned contracts)",
    description="From a template and a start date, or explicit lines that add up to the net "
    "price plus the maintenance deposit. A template plan follows later price changes on the "
    "draft; the plan is frozen at signing, with the late-penalty policy then in force.",
)
async def set_plan(
    contract_id: uuid.UUID, body: PlanSet, principal: CanManageContracts, service: Finance
) -> Statement:
    await service.set_plan(principal, contract_id, body)
    out = await service.statement(principal, contract_id)
    return await committed(service.session, out)


@contract_finance_router.post(
    "/{contract_id}/payments",
    response_model=PaymentDetail,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
    summary="Record a payment on a signed contract",
    description="Allocated to the oldest open installments (and charges, per "
    "`allocation_order`). A cheque is allocated when it clears unless `cheque_allocate_on` "
    "is `received`. Paying the last installment marks the unit sold." + LOCKING,
)
async def record_payment(
    contract_id: uuid.UUID, body: PaymentCreate, principal: CanRecord, service: Finance
) -> PaymentDetail:
    payment = await service.record_payment(principal, contract_id, body)
    out = await service.payment_detail(principal, payment.id)
    return await committed(service.session, out)


@contract_finance_router.post(
    "/{contract_id}/charges",
    response_model=ChargeOut,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
    summary="Add a charge (admin fee or other) to a signed contract",
)
async def add_charge(
    contract_id: uuid.UUID, body: ChargeCreate, principal: CanRecord, service: Finance
) -> ChargeOut:
    charge = await service.add_charge(principal, contract_id, body)
    out = ChargeOut.model_validate(charge)
    return await committed(service.session, out)


# ---------------- payments ----------------


@payments_router.get("", response_model=Page[PaymentOut], summary="List payments")
async def list_payments(
    principal: CanReadPayments,
    service: Finance,
    pagination: Pagination,
    q: Annotated[
        str | None, Query(description="Receipt, contract or cheque number, or client name")
    ] = None,
    kind: Annotated[list[PaymentKind] | None, Query()] = None,
    method: Annotated[list[PaymentMethod] | None, Query()] = None,
    cheque_status: Annotated[list[ChequeStatus] | None, Query()] = None,
    project_id: uuid.UUID | None = None,
    contract_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort: Annotated[
        str | None, Query(description="paid_on, created_at, amount, receipt_number, "
                          "cheque_due_date")
    ] = None,
) -> Page[PaymentOut]:  # fmt: skip
    return await service.list_payments(
        principal, pagination, sort, q=q, kind=kind, method=method,
        cheque_status=cheque_status, project_id=project_id, contract_id=contract_id,
        date_from=date_from, date_to=date_to,
    )  # fmt: skip


@payments_router.get(
    "/{payment_id}", response_model=PaymentDetail, responses=_ERRORS, summary="Get a payment"
)
async def get_payment(
    payment_id: uuid.UUID, principal: CanReadPayments, service: Finance
) -> PaymentDetail:
    return await service.payment_detail(principal, payment_id)


@payments_router.post(
    "/{payment_id}/reverse",
    response_model=PaymentDetail,
    responses=_ERRORS,
    summary="Reverse a payment recorded by mistake",
    description="Adds a mirror entry dated today that takes back what the payment paid for; "
    "both stay in the ledger. Returns the reversal." + LOCKING,
)
async def reverse_payment(
    payment_id: uuid.UUID, body: PaymentReverse, principal: CanReverse, service: Finance
) -> PaymentDetail:
    reversal = await service.reverse_payment(principal, payment_id, body)
    out = await service.payment_detail(principal, reversal.id)
    return await committed(service.session, out)


@payments_router.post(
    "/{payment_id}/cheque",
    response_model=PaymentDetail,
    responses=_ERRORS,
    summary="Mark a cheque cleared or bounced",
    description="Clearing allocates the cheque (when it wasn't already); a bounce takes back "
    "whatever it paid for, dated the bounce day, so late penalties pick up from there." + LOCKING,
)
async def cheque_action(
    payment_id: uuid.UUID, body: ChequeAction, principal: CanRecord, service: Finance
) -> PaymentDetail:
    await service.cheque_action(principal, payment_id, body)
    out = await service.payment_detail(principal, payment_id)
    return await committed(service.session, out)


@finance_links_router.post(
    "/reservations/{reservation_id}/refund",
    response_model=PaymentDetail,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
    tags=["reservations"],
    summary="Refund the deposit of a cancelled or expired reservation",
)
async def refund_deposit(
    reservation_id: uuid.UUID, body: RefundCreate, principal: CanRecord, service: Finance
) -> PaymentDetail:
    refund = await service.refund_deposit(principal, reservation_id, body)
    out = await service.payment_detail(principal, refund.id)
    return await committed(service.session, out)


# ---------------- charges ----------------


@charges_router.post(
    "/{charge_id}/waive",
    response_model=ChargeOut,
    responses=_ERRORS,
    summary="Waive (part of) a penalty or charge",
    description="Finance only, with a reason; audited. A penalty keeps accruing while its "
    "installment stays unpaid, but what was waived is never charged again.",
)
async def waive_charge(
    charge_id: uuid.UUID, body: ChargeWaive, principal: CanWaive, service: Finance
) -> ChargeOut:
    charge = await service.waive_charge(principal, charge_id, body)
    out = ChargeOut.model_validate(charge)
    if charge.installment_id is not None:
        out.installment_seq = await _installment_seq(service, charge)
    out.waived_by_name = principal.user.full_name_ar
    return await committed(service.session, out)


async def _installment_seq(service: FinanceService, charge: ContractCharge) -> int | None:
    inst = await service.session.get(Installment, charge.installment_id)
    return inst.seq if inst else None


# ---------------- collections ----------------


@collections_router.get(
    "", response_model=Page[CollectionRow], summary="Unpaid installments due or overdue"
)
async def list_collections(
    principal: CanReadPayments,
    service: Finance,
    pagination: Pagination,
    q: Annotated[str | None, Query(description="Contract number or client name")] = None,
    status_: Annotated[list[InstallmentStatus] | None, Query(alias="status")] = None,
    kind: Annotated[list[InstallmentKind] | None, Query()] = None,
    project_id: uuid.UUID | None = None,
    due_from: date | None = None,
    due_to: date | None = None,
    sort: Annotated[str | None, Query(description="due_date, amount, outstanding")] = None,
) -> Page[CollectionRow]:
    return await service.list_collections(
        principal, pagination, sort, q=q, status=status_, project_id=project_id,
        due_from=due_from, due_to=due_to, kind=kind,
    )  # fmt: skip


@collections_router.get("/summary", response_model=CollectionsSummary, summary="Collection totals")
async def collections_summary(
    principal: CanReadPayments, service: Finance, project_id: uuid.UUID | None = None
) -> CollectionsSummary:
    return await service.collections_summary(principal, project_id)


@collections_router.post(
    "/run-overdue",
    response_model=OverdueRunOut,
    summary="Run the overdue job now",
    description="The same job the scheduler runs every day at 01:00 Cairo: marks late "
    "installments overdue and recomputes late penalties. Safe to run any time.",
)
async def run_overdue_now(_: CanRecord, service: Finance) -> OverdueRunOut:
    return await run_overdue(service.session, utcnow())
