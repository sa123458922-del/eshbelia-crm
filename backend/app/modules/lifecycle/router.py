from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import Principal, SessionDep, require
from app.core.errors import Problem
from app.core.pagination import Page, PageParams, page_params
from app.core.permissions import Permission
from app.db.session import committed
from app.modules.lifecycle.models import CancellationStatus, TransferStatus
from app.modules.lifecycle.schemas import (
    CancellationApprove,
    CancellationDetail,
    CancellationOut,
    CancellationQuote,
    CancellationReasonCreate,
    CancellationReasonOut,
    CancellationReasonUpdate,
    CancellationRefundCreate,
    CancellationReject,
    CancellationRequest,
    CancellationWithdraw,
    ContractLifecycle,
    HandoverCreate,
    TransferDecision,
    TransferOut,
    TransferQuote,
    TransferReject,
    TransferRequest,
)
from app.modules.lifecycle.service import LifecycleService

reasons_router = APIRouter(prefix="/cancellation-reasons", tags=["contract lifecycle"])
cancellations_router = APIRouter(prefix="/cancellations", tags=["contract lifecycle"])
transfers_router = APIRouter(prefix="/transfers", tags=["contract lifecycle"])
contract_lifecycle_router = APIRouter(prefix="/contracts", tags=["contract lifecycle"])

_ERRORS: dict[int | str, dict[str, object]] = {
    403: {"model": Problem},
    404: {"model": Problem},
    409: {"model": Problem},
    422: {"model": Problem},
}

CanRead = Annotated[Principal, Depends(require(Permission.CONTRACTS_READ))]
CanConfigure = Annotated[Principal, Depends(require(Permission.SETTINGS_MANAGE))]
CanRequestCancel = Annotated[Principal, Depends(require(Permission.CONTRACTS_REQUEST_CANCELLATION))]
CanApproveCancel = Annotated[Principal, Depends(require(Permission.CONTRACTS_APPROVE_CANCELLATION))]
CanRequestTransfer = Annotated[Principal, Depends(require(Permission.CONTRACTS_REQUEST_TRANSFER))]
CanApproveTransfer = Annotated[Principal, Depends(require(Permission.CONTRACTS_APPROVE_TRANSFER))]
CanHandover = Annotated[Principal, Depends(require(Permission.CONTRACTS_HANDOVER))]
CanRefund = Annotated[Principal, Depends(require(Permission.PAYMENTS_RECORD))]
Pagination = Annotated[PageParams, Depends(page_params)]


def _service(session: SessionDep) -> LifecycleService:
    return LifecycleService(session)


Lifecycle = Annotated[LifecycleService, Depends(_service)]

# ---------------- cancellation reasons ----------------


@reasons_router.get("", response_model=list[CancellationReasonOut], summary="List reasons")
async def list_reasons(
    _: CanRead, service: Lifecycle, include_inactive: bool = False
) -> list[CancellationReasonOut]:
    return [
        CancellationReasonOut.model_validate(r)
        for r in await service.reasons(include_inactive=include_inactive)
    ]


@reasons_router.post(
    "", response_model=CancellationReasonOut, status_code=201, responses=_ERRORS, summary="Add"
)
async def create_reason(
    body: CancellationReasonCreate, _: CanConfigure, service: Lifecycle
) -> CancellationReasonOut:
    reason = await service.create_reason(body)
    return await committed(service.session, CancellationReasonOut.model_validate(reason))


@reasons_router.patch(
    "/{reason_id}", response_model=CancellationReasonOut, responses=_ERRORS, summary="Edit"
)
async def update_reason(
    reason_id: uuid.UUID, body: CancellationReasonUpdate, _: CanConfigure, service: Lifecycle
) -> CancellationReasonOut:
    reason = await service.update_reason(reason_id, body)
    return await committed(service.session, CancellationReasonOut.model_validate(reason))


# ---------------- a contract's lifecycle ----------------


@contract_lifecycle_router.get(
    "/{contract_id}/lifecycle",
    response_model=ContractLifecycle,
    responses=_ERRORS,
    summary="Cancellation, transfers and handover of a contract",
    description="With what the caller may do next (`can_*`) and, when blocked, why (an "
    "error code).",
)
async def contract_lifecycle(
    contract_id: uuid.UUID, principal: CanRead, service: Lifecycle
) -> ContractLifecycle:
    return await service.contract_lifecycle(principal, contract_id)


@contract_lifecycle_router.get(
    "/{contract_id}/cancellation-quote",
    response_model=CancellationQuote,
    responses=_ERRORS,
    summary="What cancelling would refund today",
)
async def cancellation_quote(
    contract_id: uuid.UUID, principal: CanRead, service: Lifecycle
) -> CancellationQuote:
    return await service.quote_cancellation(principal, contract_id)


@contract_lifecycle_router.post(
    "/{contract_id}/cancellations",
    response_model=CancellationDetail,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
    summary="Ask to cancel a signed contract",
    description="Snapshots the money received (cleared receipts minus reversals) and the "
    "deduction (`penalty_pct`, default `cancellation_penalty_pct`). The contract becomes "
    "`cancellation_pending` until a Sales Director decides; no receipts are taken meanwhile. "
    "Refused while cheques are pending (CHEQUES_PENDING), a transfer is pending "
    "(TRANSFER_PENDING) or the unit was handed over (CONTRACT_HANDED_OVER).",
)
async def request_cancellation(
    contract_id: uuid.UUID,
    body: CancellationRequest,
    principal: CanRequestCancel,
    service: Lifecycle,
) -> CancellationDetail:
    cancellation = await service.request_cancellation(principal, contract_id, body)
    out = await service.cancellation_detail(principal, cancellation.id)
    return await committed(service.session, out)


@contract_lifecycle_router.get(
    "/{contract_id}/transfer-quote",
    response_model=TransferQuote,
    responses=_ERRORS,
    summary="The default transfer fee and what blocks a transfer",
)
async def transfer_quote(
    contract_id: uuid.UUID, principal: CanRead, service: Lifecycle
) -> TransferQuote:
    return await service.quote_transfer(principal, contract_id)


@contract_lifecycle_router.post(
    "/{contract_id}/transfers",
    response_model=TransferOut,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
    summary="Ask to transfer a signed contract (تنازل) to new buyers",
    description="The first party is the new primary buyer. `transfer_fee` defaults to the "
    "`transfer_fee` setting. Refused while installments are overdue (TRANSFER_ARREARS, when "
    "`transfer_requires_no_arrears`), a cancellation is pending or another transfer is.",
)
async def request_transfer(
    contract_id: uuid.UUID,
    body: TransferRequest,
    principal: CanRequestTransfer,
    service: Lifecycle,
) -> TransferOut:
    transfer = await service.request_transfer(principal, contract_id, body)
    out = await service.transfer_detail(principal, transfer.id)
    return await committed(service.session, out)


@contract_lifecycle_router.post(
    "/{contract_id}/handover",
    response_model=ContractLifecycle,
    responses=_ERRORS,
    summary="Record the unit's handover",
    description="The unit becomes `delivered` (it wins over sold and contracted). Allowed "
    "before the last installment; a handed-over contract can't be cancelled.",
)
async def handover(
    contract_id: uuid.UUID, body: HandoverCreate, principal: CanHandover, service: Lifecycle
) -> ContractLifecycle:
    await service.handover(principal, contract_id, body)
    out = await service.contract_lifecycle(principal, contract_id)
    return await committed(service.session, out)


# ---------------- cancellations ----------------

CancellationFilter = Annotated[list[CancellationStatus] | None, Query(alias="status")]


@cancellations_router.get(
    "",
    response_model=Page[CancellationOut],
    summary="List cancellations",
    description="Follows the contracts' data scope.",
)
async def list_cancellations(
    principal: CanRead,
    service: Lifecycle,
    pagination: Pagination,
    status_: CancellationFilter = None,
    project_id: uuid.UUID | None = None,
    sort: Annotated[str | None, Query(description="requested_at, effective_at, refund_amount")] = (
        None
    ),
) -> Page[CancellationOut]:
    return await service.list_cancellations(
        principal, pagination, sort, status=status_, project_id=project_id
    )


@cancellations_router.get(
    "/{cancellation_id}", response_model=CancellationDetail, responses=_ERRORS, summary="Get one"
)
async def get_cancellation(
    cancellation_id: uuid.UUID, principal: CanRead, service: Lifecycle
) -> CancellationDetail:
    return await service.cancellation_detail(principal, cancellation_id)


async def _cancellation(
    service: LifecycleService, principal: Principal, cancellation_id: uuid.UUID
) -> CancellationDetail:
    out = await service.cancellation_detail(principal, cancellation_id)
    return await committed(service.session, out)


@cancellations_router.post(
    "/{cancellation_id}/approve",
    response_model=CancellationDetail,
    responses=_ERRORS,
    summary="Approve: the contract is cancelled",
    description="Give `penalty_pct` or `refund_amount` to change the deduction. In one "
    "transaction: the contract is cancelled, unpaid installments and open charges are "
    "cancelled, the broker commission is cancelled (or `clawback_due` if already paid), the "
    "unit is released and the lead is closed as lost. A requester can't approve their own.",
)
async def approve_cancellation(
    cancellation_id: uuid.UUID,
    body: CancellationApprove,
    principal: CanApproveCancel,
    service: Lifecycle,
) -> CancellationDetail:
    await service.approve_cancellation(principal, cancellation_id, body)
    return await _cancellation(service, principal, cancellation_id)


@cancellations_router.post(
    "/{cancellation_id}/reject",
    response_model=CancellationDetail,
    responses=_ERRORS,
    summary="Reject: the contract goes back to signed",
)
async def reject_cancellation(
    cancellation_id: uuid.UUID,
    body: CancellationReject,
    principal: CanApproveCancel,
    service: Lifecycle,
) -> CancellationDetail:
    await service.reject_cancellation(principal, cancellation_id, body)
    return await _cancellation(service, principal, cancellation_id)


@cancellations_router.post(
    "/{cancellation_id}/withdraw",
    response_model=CancellationDetail,
    responses=_ERRORS,
    summary="Withdraw a pending request (the requester, or an approver)",
)
async def withdraw_cancellation(
    cancellation_id: uuid.UUID,
    body: CancellationWithdraw,
    principal: CanRequestCancel,
    service: Lifecycle,
) -> CancellationDetail:
    await service.withdraw_cancellation(principal, cancellation_id, body)
    return await _cancellation(service, principal, cancellation_id)


@cancellations_router.post(
    "/{cancellation_id}/refunds",
    response_model=CancellationDetail,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
    summary="Record a refund payment",
    description="A negative payment linked to the cancellation; split it across as many "
    "payments (or issued cheques) as needed. When the whole refund is out the cancellation "
    "becomes `refunded`; reversing a refund reopens it.",
)
async def record_refund(
    cancellation_id: uuid.UUID,
    body: CancellationRefundCreate,
    principal: CanRefund,
    service: Lifecycle,
) -> CancellationDetail:
    await service.record_refund(principal, cancellation_id, body)
    return await _cancellation(service, principal, cancellation_id)


# ---------------- transfers ----------------

TransferFilter = Annotated[list[TransferStatus] | None, Query(alias="status")]


@transfers_router.get(
    "",
    response_model=Page[TransferOut],
    summary="List transfers",
    description="Follows the contracts' data scope.",
)
async def list_transfers(
    principal: CanRead,
    service: Lifecycle,
    pagination: Pagination,
    status_: TransferFilter = None,
    project_id: uuid.UUID | None = None,
    sort: Annotated[
        str | None, Query(description="requested_at, effective_date, transfer_number")
    ] = None,
) -> Page[TransferOut]:
    return await service.list_transfers(
        principal, pagination, sort, status=status_, project_id=project_id
    )


@transfers_router.get(
    "/{transfer_id}", response_model=TransferOut, responses=_ERRORS, summary="Get one"
)
async def get_transfer(
    transfer_id: uuid.UUID, principal: CanRead, service: Lifecycle
) -> TransferOut:
    return await service.transfer_detail(principal, transfer_id)


async def _transfer(
    service: LifecycleService, principal: Principal, transfer_id: uuid.UUID
) -> TransferOut:
    out = await service.transfer_detail(principal, transfer_id)
    return await committed(service.session, out)


@transfers_router.post(
    "/{transfer_id}/approve",
    response_model=TransferOut,
    responses=_ERRORS,
    summary="Approve and apply the transfer",
    description="Closes the current owners' period on the effective date and opens the new "
    "owners'; the contract's and the unit's buyer change, the fee becomes a contract charge, "
    "and the plan, remaining installments and commission stay as they are.",
)
async def approve_transfer(
    transfer_id: uuid.UUID,
    body: TransferDecision,
    principal: CanApproveTransfer,
    service: Lifecycle,
) -> TransferOut:
    await service.approve_transfer(principal, transfer_id, body)
    return await _transfer(service, principal, transfer_id)


@transfers_router.post(
    "/{transfer_id}/reject", response_model=TransferOut, responses=_ERRORS, summary="Reject"
)
async def reject_transfer(
    transfer_id: uuid.UUID,
    body: TransferReject,
    principal: CanApproveTransfer,
    service: Lifecycle,
) -> TransferOut:
    await service.reject_transfer(principal, transfer_id, body)
    return await _transfer(service, principal, transfer_id)


@transfers_router.post(
    "/{transfer_id}/withdraw",
    response_model=TransferOut,
    responses=_ERRORS,
    summary="Withdraw a pending request (the requester, or an approver)",
)
async def withdraw_transfer(
    transfer_id: uuid.UUID,
    body: TransferDecision,
    principal: CanRequestTransfer,
    service: Lifecycle,
) -> TransferOut:
    await service.withdraw_transfer(principal, transfer_id, body)
    return await _transfer(service, principal, transfer_id)
