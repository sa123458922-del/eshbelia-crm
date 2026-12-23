from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import Principal, SessionDep, require
from app.core.errors import Problem
from app.core.pagination import Page, PageParams, page_params
from app.core.permissions import Permission
from app.db.session import committed
from app.modules.sales.models import (
    ApprovalKind,
    ApprovalStatus,
    ContractStatus,
    HoldStatus,
    ReservationStatus,
)
from app.modules.sales.schemas import (
    ApprovalDecision,
    ApprovalOut,
    ApprovalRejection,
    ContractCreate,
    ContractDetail,
    ContractOut,
    ContractSign,
    ContractUpdate,
    ContractVoid,
    HoldCreate,
    HoldOut,
    HoldRelease,
    LeadSales,
    OccupancyOut,
    ReservationCancel,
    ReservationCreate,
    ReservationOut,
    ReservationUpdate,
    SignedDocument,
)
from app.modules.sales.service import SalesService

holds_router = APIRouter(prefix="/holds", tags=["holds"])
reservations_router = APIRouter(prefix="/reservations", tags=["reservations"])
contracts_router = APIRouter(prefix="/contracts", tags=["contracts"])
approvals_router = APIRouter(prefix="/approvals", tags=["approvals"])
sales_links_router = APIRouter(tags=["sales"])

_ERRORS: dict[int | str, dict[str, object]] = {
    403: {"model": Problem},
    404: {"model": Problem},
    409: {"model": Problem},
    422: {"model": Problem},
}

CanReadLeads = Annotated[Principal, Depends(require(Permission.LEADS_READ))]
CanReadProjects = Annotated[Principal, Depends(require(Permission.PROJECTS_READ))]
CanHold = Annotated[Principal, Depends(require(Permission.HOLDS_CREATE))]
CanReserve = Annotated[Principal, Depends(require(Permission.RESERVATIONS_MANAGE))]
CanReadContracts = Annotated[Principal, Depends(require(Permission.CONTRACTS_READ))]
CanManageContracts = Annotated[Principal, Depends(require(Permission.CONTRACTS_MANAGE))]
CanVoid = Annotated[Principal, Depends(require(Permission.CONTRACTS_VOID))]
CanApprove = Annotated[Principal, Depends(require(Permission.CONTRACTS_APPROVE_DISCOUNT))]
Pagination = Annotated[PageParams, Depends(page_params)]


def _sales(session: SessionDep) -> SalesService:
    return SalesService(session)


Sales = Annotated[SalesService, Depends(_sales)]
LOCKING = (
    " Locks the unit with NOWAIT: when someone else is working on it the call answers "
    "409 UNIT_LOCKED at once."
)


# ---------------- holds ----------------


@holds_router.get("", response_model=Page[HoldOut], summary="List unit holds")
async def list_holds(
    principal: CanReadLeads,
    service: Sales,
    pagination: Pagination,
    status_: Annotated[list[HoldStatus] | None, Query(alias="status")] = None,
    lead_id: uuid.UUID | None = None,
    held_by_id: uuid.UUID | None = None,
    sort: Annotated[str | None, Query(description="expires_at, created_at")] = None,
) -> Page[HoldOut]:
    return await service.list_holds(
        principal, pagination, sort, status=status_, lead_id=lead_id, held_by_id=held_by_id
    )


@holds_router.post(
    "",
    response_model=HoldOut,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
    summary="Hold a unit for a lead",
    description="A free, short hold (`hold_duration_minutes`, per project) while the client "
    "decides. The unit must be available and priced; a lead holds one unit at a time." + LOCKING,
)
async def create_hold(body: HoldCreate, principal: CanHold, service: Sales) -> HoldOut:
    hold = await service.create_hold(principal, body)
    out = await service.hold_detail(principal, hold.id)
    return await committed(service.session, out)


@holds_router.post(
    "/{hold_id}/release",
    response_model=HoldOut,
    responses=_ERRORS,
    summary="Release a hold",
)
async def release_hold(
    hold_id: uuid.UUID, body: HoldRelease, principal: CanHold, service: Sales
) -> HoldOut:
    await service.release_hold(principal, hold_id, body)
    out = await service.hold_detail(principal, hold_id)
    return await committed(service.session, out)


# ---------------- reservations ----------------


@reservations_router.get("", response_model=Page[ReservationOut], summary="List reservations")
async def list_reservations(
    principal: CanReadLeads,
    service: Sales,
    pagination: Pagination,
    q: Annotated[str | None, Query(description="Reservation number or buyer name")] = None,
    status_: Annotated[list[ReservationStatus] | None, Query(alias="status")] = None,
    project_id: uuid.UUID | None = None,
    lead_id: uuid.UUID | None = None,
    sort: Annotated[
        str | None,
        Query(description="reserved_at, expires_at, reservation_number, deposit_amount"),
    ] = None,
) -> Page[ReservationOut]:
    return await service.list_reservations(
        principal, pagination, sort, q=q, status=status_, project_id=project_id, lead_id=lead_id
    )


@reservations_router.post(
    "",
    response_model=ReservationOut,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
    summary="Reserve a unit",
    description="Freezes the unit's current price until the contract is signed or the "
    "reservation expires (`reservation_validity_days`). A hold the lead has on the unit is "
    "converted. Moves the lead to `reservation`." + LOCKING,
)
async def create_reservation(
    body: ReservationCreate, principal: CanReserve, service: Sales
) -> ReservationOut:
    reservation = await service.create_reservation(principal, body)
    out = await service.reservation_detail(principal, reservation.id)
    return await committed(service.session, out)


@reservations_router.get(
    "/{reservation_id}", response_model=ReservationOut, responses=_ERRORS, summary="A reservation"
)
async def get_reservation(
    reservation_id: uuid.UUID, principal: CanReadLeads, service: Sales
) -> ReservationOut:
    return await service.reservation_detail(principal, reservation_id)


@reservations_router.patch(
    "/{reservation_id}",
    response_model=ReservationOut,
    responses=_ERRORS,
    summary="Edit an active reservation (receipt, validity, notes)",
)
async def update_reservation(
    reservation_id: uuid.UUID, body: ReservationUpdate, principal: CanReserve, service: Sales
) -> ReservationOut:
    await service.update_reservation(principal, reservation_id, body)
    out = await service.reservation_detail(principal, reservation_id)
    return await committed(service.session, out)


@reservations_router.post(
    "/{reservation_id}/cancel",
    response_model=ReservationOut,
    responses=_ERRORS,
    summary="Cancel an active reservation",
    description="Frees the unit and moves the lead back to `negotiation`. Refunding the "
    "deposit is recorded with payments (phase 6).",
)
async def cancel_reservation(
    reservation_id: uuid.UUID, body: ReservationCancel, principal: CanReserve, service: Sales
) -> ReservationOut:
    await service.cancel_reservation(principal, reservation_id, body)
    out = await service.reservation_detail(principal, reservation_id)
    return await committed(service.session, out)


# ---------------- contracts ----------------


@contracts_router.get("", response_model=Page[ContractOut], summary="List contracts")
async def list_contracts(
    principal: CanReadContracts,
    service: Sales,
    pagination: Pagination,
    q: Annotated[str | None, Query(description="Contract number or buyer name")] = None,
    status_: Annotated[list[ContractStatus] | None, Query(alias="status")] = None,
    project_id: uuid.UUID | None = None,
    lead_id: uuid.UUID | None = None,
    contact_id: Annotated[uuid.UUID | None, Query(description="Any buyer on the contract")] = None,
    sort: Annotated[
        str | None,
        Query(description="contract_date, created_at, contract_number, net_price, signed_at"),
    ] = None,
) -> Page[ContractOut]:
    return await service.list_contracts(
        principal,
        pagination,
        sort,
        q=q,
        status=status_,
        project_id=project_id,
        lead_id=lead_id,
        contact_id=contact_id,
    )


@contracts_router.post(
    "",
    response_model=ContractDetail,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
    summary="Draft a contract",
    description="From an active reservation (its frozen price), or directly for a lead and a "
    "free unit (a cash deal). A discount above the creator's limit (`discount_limits`) puts the "
    "contract in `pending_approval` with an approval request. Moves the lead to `contract`."
    + LOCKING,
)
async def create_contract(
    body: ContractCreate, principal: CanManageContracts, service: Sales
) -> ContractDetail:
    contract = await service.create_contract(principal, body)
    out = await service.contract_detail(principal, contract.id)
    return await committed(service.session, out)


@contracts_router.get(
    "/{contract_id}", response_model=ContractDetail, responses=_ERRORS, summary="A contract"
)
async def get_contract(
    contract_id: uuid.UUID, principal: CanReadContracts, service: Sales
) -> ContractDetail:
    return await service.contract_detail(principal, contract_id)


@contracts_router.patch(
    "/{contract_id}",
    response_model=ContractDetail,
    responses=_ERRORS,
    summary="Edit an unsigned contract",
    description="Changing the discount withdraws any approval given or asked for the old one, "
    "and asks again when the new discount is above the editor's limit.",
)
async def update_contract(
    contract_id: uuid.UUID, body: ContractUpdate, principal: CanManageContracts, service: Sales
) -> ContractDetail:
    await service.update_contract(principal, contract_id, body)
    out = await service.contract_detail(principal, contract_id)
    return await committed(service.session, out)


@contracts_router.post(
    "/{contract_id}/sign",
    response_model=ContractDetail,
    responses=_ERRORS,
    summary="Mark a contract as signed",
    description="Refused (409 DISCOUNT_NOT_APPROVED) unless the discount is within the signer's "
    "limit or an approval for exactly this discount was given. The unit becomes `contracted` "
    "and the lead `won`." + LOCKING,
)
async def sign_contract(
    contract_id: uuid.UUID, body: ContractSign, principal: CanManageContracts, service: Sales
) -> ContractDetail:
    await service.sign_contract(principal, contract_id, body)
    out = await service.contract_detail(principal, contract_id)
    return await committed(service.session, out)


@contracts_router.put(
    "/{contract_id}/signed-document",
    response_model=ContractDetail,
    responses=_ERRORS,
    summary="Attach (or detach) the signed contract scan",
)
async def set_signed_document(
    contract_id: uuid.UUID, body: SignedDocument, principal: CanManageContracts, service: Sales
) -> ContractDetail:
    await service.set_signed_document(principal, contract_id, body)
    out = await service.contract_detail(principal, contract_id)
    return await committed(service.session, out)


@contracts_router.post(
    "/{contract_id}/void",
    response_model=ContractDetail,
    responses=_ERRORS,
    summary="Void an unsigned contract (sales manager and above)",
    description="The reservation it came from becomes active again while still valid; "
    "otherwise the unit is freed. Signed contracts are cancelled through the cancellation "
    "flow (phase 8).",
)
async def void_contract(
    contract_id: uuid.UUID, body: ContractVoid, principal: CanVoid, service: Sales
) -> ContractDetail:
    await service.void_contract(principal, contract_id, body)
    out = await service.contract_detail(principal, contract_id)
    return await committed(service.session, out)


# ---------------- approvals ----------------


@approvals_router.get(
    "",
    response_model=Page[ApprovalOut],
    summary="Approval requests",
    description="Discounts, cancellations and transfers. `can_decide` tells whether the "
    "caller may decide: not their own request, the kind's approve permission and, for a "
    "discount, within their limit. Cancellations and transfers are decided on "
    "`/cancellations/{cancellation_id}` and `/transfers/{transfer_id}`.",
)
async def list_approvals(
    principal: CanReadContracts,
    service: Sales,
    pagination: Pagination,
    status_: Annotated[list[ApprovalStatus] | None, Query(alias="status")] = None,
    kind: Annotated[list[ApprovalKind] | None, Query()] = None,
    mine: Annotated[bool, Query(description="Only requests I made")] = False,
    sort: Annotated[str | None, Query(description="requested_at")] = None,
) -> Page[ApprovalOut]:
    return await service.list_approvals(
        principal, pagination, sort, status=status_, kind=kind, mine=mine
    )


@approvals_router.post(
    "/{approval_id}/approve",
    response_model=ApprovalOut,
    responses=_ERRORS,
    summary="Approve a discount",
)
async def approve(
    approval_id: uuid.UUID, body: ApprovalDecision, principal: CanApprove, service: Sales
) -> ApprovalOut:
    await service.approve(principal, approval_id, body)
    out = await service.approval_detail(principal, approval_id)
    return await committed(service.session, out)


@approvals_router.post(
    "/{approval_id}/reject",
    response_model=ApprovalOut,
    responses=_ERRORS,
    summary="Reject a discount",
    description="The contract can't be signed with this discount; lowering it asks again.",
)
async def reject(
    approval_id: uuid.UUID, body: ApprovalRejection, principal: CanApprove, service: Sales
) -> ApprovalOut:
    await service.reject(principal, approval_id, body)
    out = await service.approval_detail(principal, approval_id)
    return await committed(service.session, out)


# ---------------- a lead's and a unit's sale ----------------


@sales_links_router.get(
    "/leads/{lead_id}/sales",
    response_model=LeadSales,
    responses=_ERRORS,
    summary="A lead's holds, reservations and contracts",
)
async def lead_sales(lead_id: uuid.UUID, principal: CanReadLeads, service: Sales) -> LeadSales:
    return await service.lead_sales(principal, lead_id)


@sales_links_router.get(
    "/units/{unit_id}/occupancy",
    response_model=OccupancyOut | None,
    responses=_ERRORS,
    summary="Who holds a unit now (null when it's free)",
    description="Buyer and sale details are left out (`visible: false`) when the caller "
    "can't see the lead.",
)
async def unit_occupancy(
    unit_id: uuid.UUID, principal: CanReadProjects, service: Sales
) -> OccupancyOut | None:
    return await service.unit_occupancy(principal, unit_id)
