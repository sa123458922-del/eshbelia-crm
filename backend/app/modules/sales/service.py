"""Holds, reservations, contracts and discount approvals (PLAN.md §2.4, Phase 5).

A sale always belongs to a lead and follows the lead's data scope. Sales events move the lead
through the system stages (reservation → contract → won) with ``stages.move(system=True)``;
people never set those stages by hand (change 5).
"""

from __future__ import annotations

import builtins
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import Select, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.deps import Principal
from app.core.arabic import ar_normalize, like_pattern
from app.core.clock import cairo_today, to_cairo, utcnow
from app.core.editing import check_version, soft_delete
from app.core.errors import Conflict, ErrorCode, NotFound, PermissionDenied, ValidationFailed
from app.core.pagination import Page, PageParams, Sorter, make_page, paginate_rows
from app.core.permissions import Permission, Role
from app.db.audit import record
from app.modules.audit.models import AuditAction
from app.modules.brokers.commissions import create_for_contract
from app.modules.contacts.models import Contact, ContactPhone
from app.modules.documents.models import Document, DocumentKind
from app.modules.finance import plans
from app.modules.finance.models import Payment, PaymentKind, PaymentMethod
from app.modules.inventory.models import Building, Project, Unit, UnitStatus
from app.modules.leads.models import CLOSED_STAGES, Lead, LeadStage
from app.modules.leads.scope import lead_clause
from app.modules.leads.service import LeadService
from app.modules.notifications.catalog import Kind
from app.modules.notifications.events import about_contract
from app.modules.pipeline.stages import move
from app.modules.sales.core import (
    discount_limit,
    discount_pct,
    ensure_priced,
    lock_unit,
    next_number,
    occupancy,
    occupy,
    unit_taken,
    vacate,
)
from app.modules.sales.models import (
    OPEN_CONTRACT_STATUSES,
    ApprovalKind,
    ApprovalRequest,
    ApprovalStatus,
    Contract,
    ContractParty,
    ContractStatus,
    HoldStatus,
    Reservation,
    ReservationStatus,
    UnitHold,
)
from app.modules.sales.schemas import (
    ApprovalBrief,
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
    PartyIn,
    PartyOut,
    ReservationCancel,
    ReservationCreate,
    ReservationOut,
    ReservationUpdate,
    SaleContext,
    SignedDocument,
)
from app.modules.settings.registry import DiscountLimits
from app.modules.settings.service import SettingsService
from app.modules.users.models import User

HUNDRED = Decimal(100)

RESERVATION_SORTER = Sorter(
    {
        "reserved_at": Reservation.reserved_at,
        "expires_at": Reservation.expires_at,
        "reservation_number": Reservation.reservation_number,
        "deposit_amount": Reservation.deposit_amount,
    },
    default="-reserved_at",
    tiebreaker=Reservation.id,
)
CONTRACT_SORTER = Sorter(
    {
        "contract_date": Contract.contract_date,
        "created_at": Contract.created_at,
        "contract_number": Contract.contract_number,
        "net_price": Contract.net_price,
        "signed_at": Contract.signed_at,
    },
    default="-created_at",
    tiebreaker=Contract.id,
)
HOLD_SORTER = Sorter(
    {"expires_at": UnitHold.expires_at, "created_at": UnitHold.created_at},
    default="expires_at",
    tiebreaker=UnitHold.id,
)
APPROVAL_SORTER = Sorter(
    {"requested_at": ApprovalRequest.requested_at},
    default="-requested_at",
    tiebreaker=ApprovalRequest.id,
)


def _not_found(what: str, code: ErrorCode) -> NotFound:
    return NotFound(f"{what} not found", code=code)


def _lead_closed(lead: Lead) -> Conflict:
    return Conflict(
        "This lead is closed. Reopen it, or start a new lead, to sell to this client.",
        code=ErrorCode.LEAD_CLOSED,
        extra={"stage": lead.stage.value},
    )


def _context_select(model: Any, contact_column: Any) -> Select[Any]:
    """``model`` rows with the names lists and cards show; callers add the scope."""
    agent = aliased(User)
    phone = (
        select(ContactPhone.phone_e164)
        .where(ContactPhone.contact_id == Contact.id, ContactPhone.deleted_at.is_(None))
        .order_by(ContactPhone.is_primary.desc(), ContactPhone.created_at)
        .limit(1)
        .correlate(Contact)
        .scalar_subquery()
    )
    return cast(
        Select[Any],
        select(
            model,
            Contact.full_name_ar,
            Contact.full_name_en,
            phone,
            Project.id,
            Project.name_ar,
            Project.name_en,
            Unit.code,
            Building.code,
            Lead.assigned_to_id,
            agent.full_name_ar,
        )
        .join(Lead, Lead.id == model.lead_id)
        .join(Contact, Contact.id == contact_column)
        .join(Unit, Unit.id == model.unit_id)
        .join(Building, Building.id == Unit.building_id)
        .join(Project, Project.id == Unit.project_id)
        .outerjoin(agent, agent.id == Lead.assigned_to_id),
    )


def _context(row: Any) -> dict[str, Any]:
    (_, name_ar, name_en, phone, project_id, project_ar, project_en, unit, building, agent_id,
     agent_name) = row  # fmt: skip
    return SaleContext(
        contact_name_ar=name_ar,
        contact_name_en=name_en,
        contact_phone=phone,
        project_id=project_id,
        project_name_ar=project_ar,
        project_name_en=project_en,
        unit_code=unit,
        building_code=building,
        agent_id=agent_id,
        agent_name=agent_name,
    ).model_dump()


def _scoped(stmt: Select[Any], principal: Principal) -> Select[Any]:
    clause = lead_clause(principal)
    return stmt if clause is None else stmt.where(clause)


def _search(stmt: Select[Any], q: str | None, number_column: Any) -> Select[Any]:
    """A document number fragment, or the buyer's name (Arabic-aware, every word)."""
    if not q or not q.strip():
        return stmt
    term = q.strip()
    by_name = and_(
        *(Contact.search_text.like(like_pattern(w), "\\") for w in ar_normalize(term).split())
    )
    return stmt.where(or_(number_column.ilike(like_pattern(term), "\\"), by_name))


class SalesService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.leads = LeadService(session)
        self.settings = SettingsService(session)

    # ================= shared =================

    async def _lead_for_sale(self, principal: Principal, lead_id: uuid.UUID) -> Lead:
        lead = await self.leads.visible(principal, lead_id, lock=True)
        if lead.stage in CLOSED_STAGES:
            raise _lead_closed(lead)
        return lead

    async def _active_hold(self, unit_id: uuid.UUID) -> UnitHold | None:
        hold: UnitHold | None = await self.session.scalar(
            select(UnitHold)
            .where(UnitHold.unit_id == unit_id, UnitHold.status == HoldStatus.ACTIVE)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return hold

    async def _ensure_no_other_sale(self, lead: Lead, unit_id: uuid.UUID) -> None:
        """A lead buys one unit at a time: refuse when it already holds, reserves or is
        contracting another unit (a second unit for the same client is a new lead).

        Run it with the lead locked and *before* locking the unit: a request that is going
        to be refused must not hold the unit's lock, or parallel valid requests answer
        UNIT_LOCKED and nobody gets the unit."""
        others = [
            select(UnitHold.unit_id).where(
                UnitHold.lead_id == lead.id, UnitHold.status == HoldStatus.ACTIVE
            ),
            select(Reservation.unit_id).where(
                Reservation.lead_id == lead.id, Reservation.status == ReservationStatus.ACTIVE
            ),
            select(Contract.unit_id).where(
                Contract.lead_id == lead.id, Contract.status != ContractStatus.CANCELLED
            ),
        ]
        for stmt in others:
            other = await self.session.scalar(stmt.limit(1))
            if other is not None and other != unit_id:
                raise Conflict(
                    "This lead is already buying another unit",
                    code=ErrorCode.LEAD_HAS_SALE,
                    extra={"unit_id": str(other)},
                )

    @staticmethod
    def _in_future(value: datetime, now: datetime, field: str) -> None:
        if value > now + timedelta(minutes=5):
            raise ValidationFailed(
                "This time is in the future", code=ErrorCode.ACTIVITY_IN_FUTURE,
                extra={"field": field},
            )  # fmt: skip

    # ================= holds =================

    async def create_hold(self, principal: Principal, data: HoldCreate) -> UnitHold:
        lead = await self._lead_for_sale(principal, data.lead_id)
        await self._ensure_no_other_sale(lead, data.unit_id)
        unit = await lock_unit(self.session, data.unit_id)
        if unit.status is not UnitStatus.AVAILABLE:
            raise unit_taken(unit)
        ensure_priced(unit)
        minutes = await self.settings.for_project("hold_duration_minutes", unit.project_id)
        now = utcnow()
        hold = UnitHold(
            unit_id=unit.id,
            lead_id=lead.id,
            held_by_id=principal.id,
            expires_at=now + timedelta(minutes=int(minutes)),
            notes=data.notes,
        )
        self.session.add(hold)
        await self.session.flush()
        await occupy(self.session, unit, UnitStatus.ON_HOLD, lead, hold_id=hold.id)
        lead.unit_id = unit.id
        await self.session.flush()
        return hold

    async def _hold(self, principal: Principal, hold_id: uuid.UUID) -> UnitHold:
        stmt = _scoped(
            select(UnitHold).join(Lead, Lead.id == UnitHold.lead_id).where(UnitHold.id == hold_id),
            principal,
        )
        hold: UnitHold | None = await self.session.scalar(stmt)
        if hold is None:
            raise _not_found("Hold", ErrorCode.HOLD_NOT_FOUND)
        return hold

    async def release_hold(
        self, principal: Principal, hold_id: uuid.UUID, data: HoldRelease
    ) -> UnitHold:
        found = await self._hold(principal, hold_id)
        lead = await self.leads.visible(principal, found.lead_id, lock=True)
        unit = await lock_unit(self.session, found.unit_id)
        hold = await self._active_hold(unit.id)
        if hold is None or hold.id != found.id:
            raise Conflict(
                "This hold has already ended", code=ErrorCode.HOLD_NOT_ACTIVE,
                extra={"status": found.status.value},
            )  # fmt: skip
        check_version(hold.version, data.version)
        await self.end_hold(hold, unit, lead, HoldStatus.RELEASED, data.reason)
        return hold

    async def end_hold(
        self, hold: UnitHold, unit: Unit, lead: Lead, status: HoldStatus, reason: str | None
    ) -> None:
        hold.status = status
        hold.closed_at = utcnow()
        hold.release_reason = reason
        row = await occupancy(self.session, unit.id, lock=True)
        if row is not None and row.hold_id == hold.id and row.stage is UnitStatus.ON_HOLD:
            await vacate(self.session, unit)
        if lead.unit_id == unit.id:
            lead.unit_id = None
        await self.session.flush()

    async def release_lead_holds(self, lead: Lead, reason: str) -> None:
        """Free any unit a lead holds (it was closed as lost). The caller holds the lead lock."""
        holds = await self.session.scalars(
            select(UnitHold).where(
                UnitHold.lead_id == lead.id, UnitHold.status == HoldStatus.ACTIVE
            )
        )
        for found in holds.all():
            unit = await lock_unit(self.session, found.unit_id)
            hold = await self._active_hold(unit.id)
            if hold is not None and hold.id == found.id:
                await self.end_hold(hold, unit, lead, HoldStatus.RELEASED, reason)

    async def list_holds(
        self,
        principal: Principal,
        params: PageParams,
        sort: str | None,
        *,
        status: builtins.list[HoldStatus] | None = None,
        lead_id: uuid.UUID | None = None,
        held_by_id: uuid.UUID | None = None,
    ) -> Page[HoldOut]:
        stmt = _scoped(_context_select(UnitHold, Lead.contact_id), principal)
        if status:
            stmt = stmt.where(UnitHold.status.in_(status))
        if lead_id is not None:
            stmt = stmt.where(UnitHold.lead_id == lead_id)
        if held_by_id is not None:
            stmt = stmt.where(UnitHold.held_by_id == held_by_id)
        rows, total = await paginate_rows(self.session, stmt, params, HOLD_SORTER.parse(sort))
        return make_page([self.hold_out(r) for r in rows], total, params)

    @staticmethod
    def hold_out(row: Any) -> HoldOut:
        return HoldOut.model_validate(row[0]).model_copy(update=_context(row))

    async def hold_detail(self, principal: Principal, hold_id: uuid.UUID) -> HoldOut:
        stmt = _scoped(_context_select(UnitHold, Lead.contact_id), principal)
        row = (
            await self.session.execute(
                stmt.where(UnitHold.id == hold_id).execution_options(populate_existing=True)
            )
        ).first()
        if row is None:
            raise _not_found("Hold", ErrorCode.HOLD_NOT_FOUND)
        return self.hold_out(row)

    # ================= reservations =================

    async def create_reservation(
        self, principal: Principal, data: ReservationCreate
    ) -> Reservation:
        lead = await self._lead_for_sale(principal, data.lead_id)
        await self._ensure_no_other_sale(lead, data.unit_id)
        unit = await lock_unit(self.session, data.unit_id)
        hold = await self._take_unit(unit, lead)
        price = ensure_priced(unit)
        if data.deposit_amount > price:
            raise ValidationFailed(
                "The deposit can't be more than the unit's price",
                code=ErrorCode.VALIDATION_FAILED, extra={"field": "deposit_amount"},
            )  # fmt: skip
        await self._ensure_receipt_free(data.receipt_number)
        now = utcnow()
        reserved_at = data.reserved_at or now
        self._in_future(reserved_at, now, "reserved_at")
        days = await self.settings.for_project("reservation_validity_days", unit.project_id)
        expires_at = max(reserved_at, now) + timedelta(days=int(days))
        reservation = Reservation(
            reservation_number=await next_number(self.session, "R", reserved_at),
            unit_id=unit.id,
            lead_id=lead.id,
            contact_id=lead.contact_id,
            hold_id=hold.id if hold else None,
            price_list_id=unit.price_list_id,
            unit_price_snapshot=price,
            deposit_amount=data.deposit_amount,
            receipt_number=data.receipt_number,
            reserved_at=reserved_at,
            expires_at=expires_at,
            notes=data.notes,
        )
        self.session.add(reservation)
        await self.session.flush()
        deposit = Payment(
            receipt_number=await next_number(self.session, "P", reserved_at),
            kind=PaymentKind.RECEIPT,
            contact_id=lead.contact_id,
            reservation_id=reservation.id,
            amount=data.deposit_amount,
            paid_on=to_cairo(reserved_at).date(),
            method=PaymentMethod(data.deposit_method),
            bank_reference=data.deposit_reference,
            recorded_by_id=principal.id,
            notes=reservation.reservation_number,
        )
        self.session.add(deposit)
        await self.session.flush()
        reservation.deposit_payment_id = deposit.id
        await occupy(
            self.session, unit, UnitStatus.RESERVED, lead,
            hold_id=reservation.hold_id, reservation_id=reservation.id,
        )  # fmt: skip
        lead.unit_id = unit.id
        if lead.stage not in (LeadStage.RESERVATION, LeadStage.CONTRACT, LeadStage.WON):
            move(
                self.session, lead, LeadStage.RESERVATION, actor_id=principal.id, system=True,
                note=reservation.reservation_number,
            )  # fmt: skip
        await self.session.flush()
        return reservation

    async def _take_unit(self, unit: Unit, lead: Lead) -> UnitHold | None:
        """The unit must be free, or held by this lead (that hold is converted). Callers
        run ``_ensure_no_other_sale`` before locking the unit."""
        if unit.status is UnitStatus.AVAILABLE:
            return None
        if unit.status is UnitStatus.ON_HOLD:
            hold = await self._active_hold(unit.id)
            if hold is not None and hold.lead_id == lead.id:
                hold.status = HoldStatus.CONVERTED
                hold.closed_at = utcnow()
                return hold
        raise unit_taken(unit)

    async def _ensure_receipt_free(
        self, receipt: str | None, exclude: uuid.UUID | None = None
    ) -> None:
        if receipt is None:
            return
        stmt = select(Reservation.id).where(Reservation.receipt_number == receipt)
        if exclude is not None:
            stmt = stmt.where(Reservation.id != exclude)
        if await self.session.scalar(stmt.limit(1)) is not None:
            raise Conflict(
                "This receipt number is already used", code=ErrorCode.CODE_TAKEN,
                extra={"field": "receipt_number"},
            )  # fmt: skip

    async def visible_reservation(
        self, principal: Principal, reservation_id: uuid.UUID, *, lock: bool = False
    ) -> Reservation:
        stmt = _scoped(
            select(Reservation)
            .join(Lead, Lead.id == Reservation.lead_id)
            .where(Reservation.id == reservation_id),
            principal,
        )
        if lock:
            stmt = stmt.with_for_update(of=Reservation).execution_options(populate_existing=True)
        reservation: Reservation | None = await self.session.scalar(stmt)
        if reservation is None:
            raise _not_found("Reservation", ErrorCode.RESERVATION_NOT_FOUND)
        return reservation

    @staticmethod
    def _ensure_active(reservation: Reservation) -> None:
        if reservation.status is not ReservationStatus.ACTIVE:
            raise Conflict(
                "This reservation is no longer active", code=ErrorCode.RESERVATION_NOT_ACTIVE,
                extra={"status": reservation.status.value},
            )  # fmt: skip

    async def update_reservation(
        self, principal: Principal, reservation_id: uuid.UUID, data: ReservationUpdate
    ) -> Reservation:
        reservation = await self.visible_reservation(principal, reservation_id, lock=True)
        check_version(reservation.version, data.version)
        self._ensure_active(reservation)
        fields = data.model_fields_set - {"version"}
        if "receipt_number" in fields:
            await self._ensure_receipt_free(data.receipt_number, exclude=reservation.id)
            reservation.receipt_number = data.receipt_number
        if "expires_at" in fields:
            if data.expires_at is None or data.expires_at <= utcnow():
                raise ValidationFailed(
                    "Pick a time in the future", code=ErrorCode.VALIDATION_FAILED,
                    extra={"field": "expires_at"},
                )  # fmt: skip
            if data.expires_at != reservation.expires_at:
                reservation.expiry_notice_at = None  # remind the new end
            reservation.expires_at = data.expires_at
        if "notes" in fields:
            reservation.notes = data.notes
        await self.session.flush()
        return reservation

    async def cancel_reservation(
        self, principal: Principal, reservation_id: uuid.UUID, data: ReservationCancel
    ) -> Reservation:
        found = await self.visible_reservation(principal, reservation_id)
        lead = await self.leads.visible(principal, found.lead_id, lock=True)
        unit = await lock_unit(self.session, found.unit_id)
        reservation = await self.visible_reservation(principal, reservation_id, lock=True)
        check_version(reservation.version, data.version)
        self._ensure_active(reservation)
        await self.end_reservation(
            reservation, unit, lead, ReservationStatus.CANCELLED, data.reason, principal.id
        )
        return reservation

    async def end_reservation(
        self,
        reservation: Reservation,
        unit: Unit,
        lead: Lead,
        status: ReservationStatus,
        reason: str | None,
        actor_id: uuid.UUID | None,
    ) -> None:
        reservation.status = status
        reservation.closed_at = utcnow()
        reservation.cancel_reason = reason
        row = await occupancy(self.session, unit.id, lock=True)
        if row is not None and row.reservation_id == reservation.id and row.contract_id is None:
            await vacate(self.session, unit)
        if lead.unit_id == unit.id:
            lead.unit_id = None
        if lead.stage is LeadStage.RESERVATION:
            move(
                self.session, lead, LeadStage.NEGOTIATION, actor_id=actor_id, system=True,
                note=f"{reservation.reservation_number}: {reason or status.value}",
            )  # fmt: skip
        await self.session.flush()

    def _reservation_select(self) -> Select[Any]:
        live_contract = (
            select(Contract.id)
            .where(
                Contract.reservation_id == Reservation.id,
                Contract.status != ContractStatus.CANCELLED,
            )
            .limit(1)
            .correlate(Reservation)
            .scalar_subquery()
        )
        deposit_receipt = (
            select(Payment.receipt_number)
            .where(Payment.id == Reservation.deposit_payment_id)
            .correlate(Reservation)
            .scalar_subquery()
        )
        # Refunds are negative; a reversed refund comes back as a positive reversal.
        refunded = (
            select(func.coalesce(-func.sum(Payment.amount), 0))
            .where(
                Payment.reservation_id == Reservation.id,
                or_(
                    Payment.kind == PaymentKind.REFUND,
                    and_(Payment.kind == PaymentKind.REVERSAL, Payment.amount > 0),
                ),
            )
            .correlate(Reservation)
            .scalar_subquery()
        )
        return _context_select(Reservation, Reservation.contact_id).add_columns(
            live_contract, deposit_receipt, refunded
        )

    @staticmethod
    def reservation_out(row: Any) -> ReservationOut:
        return ReservationOut.model_validate(row[0]).model_copy(
            update={
                **_context(row[:11]),
                "contract_id": row[11],
                "deposit_receipt_number": row[12],
                "deposit_refunded": row[13],
            }
        )

    async def list_reservations(
        self,
        principal: Principal,
        params: PageParams,
        sort: str | None,
        *,
        q: str | None = None,
        status: builtins.list[ReservationStatus] | None = None,
        project_id: uuid.UUID | None = None,
        lead_id: uuid.UUID | None = None,
    ) -> Page[ReservationOut]:
        stmt = _scoped(self._reservation_select(), principal)
        stmt = _search(stmt, q, Reservation.reservation_number)
        if status:
            stmt = stmt.where(Reservation.status.in_(status))
        if project_id is not None:
            stmt = stmt.where(Unit.project_id == project_id)
        if lead_id is not None:
            stmt = stmt.where(Reservation.lead_id == lead_id)
        rows, total = await paginate_rows(
            self.session, stmt, params, RESERVATION_SORTER.parse(sort)
        )
        return make_page([self.reservation_out(r) for r in rows], total, params)

    async def reservation_detail(
        self, principal: Principal, reservation_id: uuid.UUID
    ) -> ReservationOut:
        stmt = _scoped(self._reservation_select(), principal).where(
            Reservation.id == reservation_id
        )
        row = (await self.session.execute(stmt.execution_options(populate_existing=True))).first()
        if row is None:
            raise _not_found("Reservation", ErrorCode.RESERVATION_NOT_FOUND)
        return self.reservation_out(row)

    # ================= contracts =================

    async def create_contract(self, principal: Principal, data: ContractCreate) -> Contract:
        reservation: Reservation | None = None
        if data.reservation_id is not None:
            found = await self.visible_reservation(principal, data.reservation_id)
            lead = await self._lead_for_sale(principal, found.lead_id)
            unit = await lock_unit(self.session, found.unit_id)
            reservation = await self.visible_reservation(principal, found.id, lock=True)
            self._ensure_active(reservation)
            reservation.status = ReservationStatus.CONVERTED
            reservation.closed_at = utcnow()
            list_price = reservation.unit_price_snapshot
            price_list_id = reservation.price_list_id
            hold_id = reservation.hold_id
        else:
            assert data.lead_id is not None
            assert data.unit_id is not None
            lead = await self._lead_for_sale(principal, data.lead_id)
            await self._ensure_no_other_sale(lead, data.unit_id)
            unit = await lock_unit(self.session, data.unit_id)
            if unit.status is UnitStatus.RESERVED:
                raise Conflict(
                    "This unit is reserved: make the contract from its reservation",
                    code=ErrorCode.UNIT_NOT_AVAILABLE, extra={"status": unit.status.value},
                )  # fmt: skip
            hold = await self._take_unit(unit, lead)
            list_price = ensure_priced(unit)
            price_list_id = unit.price_list_id
            hold_id = hold.id if hold else None

        self._check_discount(data.discount_amount, list_price)
        parties = await self._parties(data.parties, lead.contact_id)
        now = utcnow()
        contract_date = data.contract_date or cairo_today(now)
        contract = Contract(
            contract_number=await next_number(self.session, "C", now),
            unit_id=unit.id,
            project_id=unit.project_id,
            lead_id=lead.id,
            contact_id=lead.contact_id,
            reservation_id=reservation.id if reservation else None,
            price_list_id=price_list_id,
            contract_date=contract_date,
            delivery_date=data.delivery_date,
            list_price=list_price,
            discount_amount=data.discount_amount,
            maintenance_deposit=data.maintenance_deposit,
            notes=data.notes,
        )
        self.session.add(contract)
        await self.session.flush()
        self._add_parties(contract, parties, contract_date)
        await occupy(
            self.session, unit, UnitStatus.RESERVED, lead, hold_id=hold_id,
            reservation_id=contract.reservation_id, contract_id=contract.id,
        )  # fmt: skip
        lead.unit_id = unit.id
        if lead.stage is not LeadStage.CONTRACT:
            move(
                self.session, lead, LeadStage.CONTRACT, actor_id=principal.id, system=True,
                note=contract.contract_number,
            )  # fmt: skip
        await self._review_discount(principal, contract, None)
        await self.session.flush()
        return contract

    @staticmethod
    def _check_discount(discount: Decimal, list_price: Decimal) -> None:
        if discount >= list_price:
            raise ValidationFailed(
                "The discount must be less than the price", code=ErrorCode.VALIDATION_FAILED,
                extra={"field": "discount_amount"},
            )  # fmt: skip

    async def _parties(
        self, given: builtins.list[PartyIn] | None, lead_contact: uuid.UUID
    ) -> builtins.list[PartyIn]:
        if not given:
            return [PartyIn(contact_id=lead_contact, share_pct=HUNDRED)]
        ids = [p.contact_id for p in given]
        if len(set(ids)) != len(ids) or sum(p.share_pct for p in given) != HUNDRED:
            raise ValidationFailed(
                "Each buyer once, and shares adding up to 100%",
                code=ErrorCode.PARTY_SHARES_INVALID, extra={"field": "parties"},
            )  # fmt: skip
        if lead_contact not in ids:
            raise ValidationFailed(
                "The lead's client must be one of the buyers",
                code=ErrorCode.PARTY_SHARES_INVALID, extra={"field": "parties"},
            )  # fmt: skip
        found = set(
            (await self.session.scalars(select(Contact.id).where(Contact.id.in_(ids)))).all()
        )
        if found != set(ids):
            raise NotFound("Contact not found", code=ErrorCode.CONTACT_NOT_FOUND)
        # The lead's client first: it's the primary buyer.
        return sorted(given, key=lambda p: p.contact_id != lead_contact)

    def _add_parties(
        self, contract: Contract, parties: builtins.list[PartyIn], valid_from: Any
    ) -> None:
        for party in parties:
            self.session.add(
                ContractParty(
                    contract_id=contract.id,
                    contact_id=party.contact_id,
                    share_pct=party.share_pct,
                    is_primary=party.contact_id == contract.contact_id,
                    valid_from=valid_from,
                )
            )

    async def _review_discount(
        self, principal: Principal, contract: Contract, notes: str | None
    ) -> None:
        """Ask for approval when the discount is over the editor's limit (change 4)."""
        pct = discount_pct(contract.discount_amount, contract.list_price)
        if pct <= await discount_limit(self.session, principal):
            contract.status = ContractStatus.DRAFT
            return
        contract.status = ContractStatus.PENDING_APPROVAL
        self.session.add(
            ApprovalRequest(
                kind=ApprovalKind.CONTRACT_DISCOUNT,
                contract_id=contract.id,
                required_discount_pct=pct,
                payload={
                    "list_price": str(contract.list_price),
                    "discount_amount": str(contract.discount_amount),
                },
                requested_by_id=principal.id,
                request_notes=notes,
            )
        )
        await self.session.flush()
        limits = await SettingsService(self.session).get("discount_limits")
        assert isinstance(limits, DiscountLimits)
        await about_contract(
            self.session, Kind.DISCOUNT_REQUESTED, contract, actor_id=principal.id, pct=pct,
            roles=frozenset(r for r in Role if limits.for_role(r) >= pct),
        )  # fmt: skip

    async def visible_contract(
        self, principal: Principal, contract_id: uuid.UUID, *, lock: bool = False
    ) -> Contract:
        stmt = _scoped(
            select(Contract)
            .join(Lead, Lead.id == Contract.lead_id)
            .where(Contract.id == contract_id),
            principal,
        )
        if lock:
            stmt = stmt.with_for_update(of=Contract).execution_options(populate_existing=True)
        contract: Contract | None = await self.session.scalar(stmt)
        if contract is None:
            raise _not_found("Contract", ErrorCode.CONTRACT_NOT_FOUND)
        return contract

    @staticmethod
    def _ensure_open(contract: Contract) -> None:
        if contract.status not in OPEN_CONTRACT_STATUSES:
            raise Conflict(
                "Only an unsigned contract can be changed", code=ErrorCode.CONTRACT_NOT_DRAFT,
                extra={"status": contract.status.value},
            )  # fmt: skip

    async def _withdraw_pending(self, contract: Contract, actor_id: uuid.UUID, why: str) -> None:
        pending = await self.session.scalars(
            select(ApprovalRequest)
            .where(
                ApprovalRequest.contract_id == contract.id,
                ApprovalRequest.kind == ApprovalKind.CONTRACT_DISCOUNT,
                ApprovalRequest.status == ApprovalStatus.PENDING,
            )
            .with_for_update()
        )
        for request in pending.all():
            request.status = ApprovalStatus.WITHDRAWN
            request.decided_at = utcnow()
            request.decided_by_id = actor_id
            request.decision_notes = why

    async def update_contract(
        self, principal: Principal, contract_id: uuid.UUID, data: ContractUpdate
    ) -> Contract:
        contract = await self.visible_contract(principal, contract_id, lock=True)
        check_version(contract.version, data.version)
        self._ensure_open(contract)
        fields = data.model_fields_set - {"version", "approval_notes"}
        for name in ("contract_date", "delivery_date", "maintenance_deposit", "notes"):
            if name in fields:
                value = getattr(data, name)
                if value is None and name in ("contract_date", "maintenance_deposit"):
                    raise ValidationFailed(f"{name} can't be empty", extra={"field": name})
                setattr(contract, name, value)
        if "parties" in fields:
            parties = await self._parties(data.parties, contract.contact_id)
            current = await self.session.scalars(
                select(ContractParty).where(ContractParty.contract_id == contract.id)
            )
            for party in current.all():
                soft_delete(party, principal.id)
            await self.session.flush()
            self._add_parties(contract, parties, contract.contract_date)
        if (
            "discount_amount" in fields
            and data.discount_amount is not None
            and data.discount_amount != contract.discount_amount
        ):
            self._check_discount(data.discount_amount, contract.list_price)
            # A new discount voids any approval given or asked for the old one.
            await self._withdraw_pending(contract, principal.id, "discount changed")
            contract.discount_approval_id = None
            contract.discount_amount = data.discount_amount
            await self._review_discount(principal, contract, data.approval_notes)
        await self.session.flush()
        if fields & {"discount_amount", "maintenance_deposit"}:
            await self.session.refresh(contract, attribute_names=["net_price"])
            await plans.refresh_draft_plan(self.session, contract)
        return contract

    async def _approval(self, approval_id: uuid.UUID | None) -> ApprovalRequest | None:
        if approval_id is None:
            return None
        return await self.session.get(ApprovalRequest, approval_id)

    async def sign_blocker(self, contract: Contract, principal: Principal) -> str | None:
        """Why ``principal`` can't sign now (an error code), or None."""
        if contract.status is ContractStatus.PENDING_APPROVAL:
            return ErrorCode.DISCOUNT_NOT_APPROVED.value
        if contract.status is not ContractStatus.DRAFT:
            return ErrorCode.CONTRACT_NOT_DRAFT.value
        pct = discount_pct(contract.discount_amount, contract.list_price)
        # The decision on the current discount, if one was asked for (a new discount clears it).
        decision = await self._approval(contract.discount_approval_id)
        matches = decision is not None and decision.required_discount_pct == pct
        if matches and decision is not None and decision.status is ApprovalStatus.REJECTED:
            return ErrorCode.DISCOUNT_NOT_APPROVED.value
        within_limit = pct <= await discount_limit(self.session, principal)
        approved = matches and decision is not None and decision.status is ApprovalStatus.APPROVED
        if not (within_limit or approved):
            return ErrorCode.DISCOUNT_NOT_APPROVED.value
        # A contract is signed with its payment plan (phase 6).
        return await plans.sign_problem(self.session, contract)

    async def sign_contract(
        self, principal: Principal, contract_id: uuid.UUID, data: ContractSign
    ) -> Contract:
        found = await self.visible_contract(principal, contract_id)
        lead = await self.leads.visible(principal, found.lead_id, lock=True)
        unit = await lock_unit(self.session, found.unit_id)
        contract = await self.visible_contract(principal, contract_id, lock=True)
        check_version(contract.version, data.version)
        blocker = await self.sign_blocker(contract, principal)
        if blocker == ErrorCode.CONTRACT_NOT_DRAFT.value:
            self._ensure_open(contract)
        if blocker == ErrorCode.PLAN_REQUIRED.value:
            raise Conflict("Choose the payment plan before signing", code=ErrorCode.PLAN_REQUIRED)
        if blocker == ErrorCode.PLAN_OUT_OF_DATE.value:
            raise Conflict(
                "The payment plan no longer adds up to the contract's price: set it again",
                code=ErrorCode.PLAN_OUT_OF_DATE,
            )
        if blocker is not None:
            raise Conflict(
                "The discount on this contract needs an approval first",
                code=ErrorCode.DISCOUNT_NOT_APPROVED,
                extra={
                    "discount_pct": str(discount_pct(contract.discount_amount, contract.list_price))
                },
            )
        now = utcnow()
        signed_at = data.signed_at or now
        self._in_future(signed_at, now, "signed_at")
        if data.signed_document_id is not None:
            await self._signed_document(contract, data.signed_document_id)
            contract.signed_document_id = data.signed_document_id
        contract.status = ContractStatus.SIGNED
        contract.signed_at = signed_at
        contract.signed_by_id = principal.id
        await occupy(
            self.session, unit, UnitStatus.CONTRACTED, lead,
            contact_id=contract.contact_id, reservation_id=contract.reservation_id,
            contract_id=contract.id,
        )  # fmt: skip
        if lead.stage is not LeadStage.WON:
            move(
                self.session, lead, LeadStage.WON, actor_id=principal.id, system=True,
                note=contract.contract_number,
            )  # fmt: skip
        lead.won_at = signed_at
        await self.session.flush()
        # The broker's commission first, so the deposit allocated below can make it eligible.
        await create_for_contract(self.session, contract, lead, unit.unit_type)
        await plans.on_signed(self.session, contract, unit, lead)
        await about_contract(self.session, Kind.CONTRACT_SIGNED, contract, actor_id=principal.id)
        return contract

    async def _signed_document(self, contract: Contract, document_id: uuid.UUID) -> Document:
        document = await self.session.scalar(
            select(Document).where(Document.id == document_id, Document.contract_id == contract.id)
        )
        if document is None:
            raise NotFound("Document not found", code=ErrorCode.DOCUMENT_NOT_FOUND)
        if document.kind is not DocumentKind.CONTRACT_PDF:
            raise ValidationFailed(
                "Choose the signed contract scan", code=ErrorCode.DOCUMENT_TYPE_INVALID,
                extra={"field": "signed_document_id"},
            )  # fmt: skip
        return document

    async def set_signed_document(
        self, principal: Principal, contract_id: uuid.UUID, data: SignedDocument
    ) -> Contract:
        contract = await self.visible_contract(principal, contract_id, lock=True)
        check_version(contract.version, data.version)
        if contract.status is ContractStatus.CANCELLED:
            self._ensure_open(contract)
        if data.document_id is not None:
            await self._signed_document(contract, data.document_id)
        contract.signed_document_id = data.document_id
        await self.session.flush()
        return contract

    async def void_contract(
        self, principal: Principal, contract_id: uuid.UUID, data: ContractVoid
    ) -> Contract:
        """Cancel an unsigned draft (a mistake, or the client walked away before signing).
        A reservation it came from becomes active again while still valid."""
        found = await self.visible_contract(principal, contract_id)
        lead = await self.leads.visible(principal, found.lead_id, lock=True)
        unit = await lock_unit(self.session, found.unit_id)
        contract = await self.visible_contract(principal, contract_id, lock=True)
        check_version(contract.version, data.version)
        self._ensure_open(contract)
        now = utcnow()
        await self._withdraw_pending(contract, principal.id, "contract voided")
        contract.status = ContractStatus.CANCELLED
        contract.cancelled_at = now
        contract.cancel_reason = data.reason
        record(
            self.session, AuditAction.UPDATE, "contracts", contract.id,
            before={"status": "draft"}, after={"status": "cancelled", "voided": True},
            reason=data.reason,
        )  # fmt: skip
        reservation = None
        if contract.reservation_id is not None:
            reservation = await self.session.scalar(
                select(Reservation)
                .where(Reservation.id == contract.reservation_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        if reservation is not None and reservation.expires_at > now:
            reservation.status = ReservationStatus.ACTIVE
            reservation.closed_at = None
            await occupy(
                self.session, unit, UnitStatus.RESERVED, lead,
                hold_id=reservation.hold_id, reservation_id=reservation.id,
            )  # fmt: skip
            move(
                self.session, lead, LeadStage.RESERVATION, actor_id=principal.id, system=True,
                note=f"{contract.contract_number}: {data.reason}",
            )  # fmt: skip
        else:
            if reservation is not None:
                reservation.status = ReservationStatus.EXPIRED
                reservation.closed_at = now
            await vacate(self.session, unit)
            if lead.unit_id == unit.id:
                lead.unit_id = None
            move(
                self.session, lead, LeadStage.NEGOTIATION, actor_id=principal.id, system=True,
                note=f"{contract.contract_number}: {data.reason}",
            )  # fmt: skip
        await self.session.flush()
        return contract

    def _contract_select(self) -> Select[Any]:
        return _context_select(Contract, Contract.contact_id)

    @staticmethod
    def contract_out(row: Any) -> ContractOut:
        return ContractOut.model_validate(row[0]).model_copy(update=_context(row))

    async def list_contracts(
        self,
        principal: Principal,
        params: PageParams,
        sort: str | None,
        *,
        q: str | None = None,
        status: builtins.list[ContractStatus] | None = None,
        project_id: uuid.UUID | None = None,
        lead_id: uuid.UUID | None = None,
        contact_id: uuid.UUID | None = None,
    ) -> Page[ContractOut]:
        stmt = _scoped(self._contract_select(), principal)
        stmt = _search(stmt, q, Contract.contract_number)
        if status:
            stmt = stmt.where(Contract.status.in_(status))
        if project_id is not None:
            stmt = stmt.where(Contract.project_id == project_id)
        if lead_id is not None:
            stmt = stmt.where(Contract.lead_id == lead_id)
        if contact_id is not None:
            stmt = stmt.where(
                exists(
                    select(ContractParty.id).where(
                        ContractParty.contract_id == Contract.id,
                        ContractParty.contact_id == contact_id,
                    )
                )
            )
        rows, total = await paginate_rows(self.session, stmt, params, CONTRACT_SORTER.parse(sort))
        return make_page([self.contract_out(r) for r in rows], total, params)

    async def contract_detail(self, principal: Principal, contract_id: uuid.UUID) -> ContractDetail:
        stmt = _scoped(self._contract_select(), principal).where(Contract.id == contract_id)
        row = (await self.session.execute(stmt.execution_options(populate_existing=True))).first()
        if row is None:
            raise _not_found("Contract", ErrorCode.CONTRACT_NOT_FOUND)
        contract: Contract = row[0]
        detail = ContractDetail.model_validate(contract).model_copy(update=_context(row))
        party_rows = await self.session.execute(
            select(ContractParty, Contact.full_name_ar, Contact.full_name_en)
            .join(Contact, Contact.id == ContractParty.contact_id)
            .where(ContractParty.contract_id == contract.id)
            .order_by(
                ContractParty.valid_to.is_(None).desc(),  # current owners, then former
                ContractParty.valid_from.desc(),
                ContractParty.is_primary.desc(),
                ContractParty.created_at,
            )
        )
        detail.parties = [
            PartyOut.model_validate(p).model_copy(
                update={"contact_name_ar": ar, "contact_name_en": en}
            )
            for p, ar, en in party_rows
        ]
        detail.approvals = await self._approval_briefs(contract.id)
        if contract.reservation_id is not None:
            reservation = await self.session.get(Reservation, contract.reservation_id)
            if reservation is not None:
                detail.reservation_number = reservation.reservation_number
                detail.deposit_amount = reservation.deposit_amount
        if principal.can(Permission.CONTRACTS_MANAGE):
            blocker = await self.sign_blocker(contract, principal)
            detail.can_sign = blocker is None
            detail.sign_blocked_reason = blocker
            detail.my_discount_limit = await discount_limit(self.session, principal)
        return detail

    async def _approval_briefs(self, contract_id: uuid.UUID) -> builtins.list[ApprovalBrief]:
        requester, decider = aliased(User), aliased(User)
        rows = await self.session.execute(
            select(ApprovalRequest, requester.full_name_ar, decider.full_name_ar)
            .join(requester, requester.id == ApprovalRequest.requested_by_id)
            .outerjoin(decider, decider.id == ApprovalRequest.decided_by_id)
            .where(ApprovalRequest.contract_id == contract_id)
            .order_by(ApprovalRequest.requested_at.desc())
        )
        return [
            ApprovalBrief.model_validate(a).model_copy(
                update={"requested_by_name": r, "decided_by_name": d}
            )
            for a, r, d in rows
        ]

    # ================= approvals =================

    async def list_approvals(
        self,
        principal: Principal,
        params: PageParams,
        sort: str | None,
        *,
        status: builtins.list[ApprovalStatus] | None = None,
        kind: builtins.list[ApprovalKind] | None = None,
        mine: bool = False,
    ) -> Page[ApprovalOut]:
        stmt = self._approval_select()
        stmt = _scoped(stmt, principal)
        if mine:
            stmt = stmt.where(ApprovalRequest.requested_by_id == principal.id)
        if kind:
            stmt = stmt.where(ApprovalRequest.kind.in_(kind))
        if status:
            stmt = stmt.where(ApprovalRequest.status.in_(status))
        rows, total = await paginate_rows(self.session, stmt, params, APPROVAL_SORTER.parse(sort))
        limit = await discount_limit(self.session, principal)
        return make_page([self._approval_out(r, principal, limit) for r in rows], total, params)

    def _approval_select(self) -> Select[Any]:
        agent, requester, decider = aliased(User), aliased(User), aliased(User)
        phone = (
            select(ContactPhone.phone_e164)
            .where(ContactPhone.contact_id == Contact.id, ContactPhone.deleted_at.is_(None))
            .order_by(ContactPhone.is_primary.desc(), ContactPhone.created_at)
            .limit(1)
            .correlate(Contact)
            .scalar_subquery()
        )
        return cast(
            Select[Any],
            select(
                ApprovalRequest,
                Contact.full_name_ar,
                Contact.full_name_en,
                phone,
                Project.id,
                Project.name_ar,
                Project.name_en,
                Unit.code,
                Building.code,
                Lead.assigned_to_id,
                agent.full_name_ar,
                Contract.contract_number,
                Contract.list_price,
                Contract.discount_amount,
                Contract.net_price,
                requester.full_name_ar,
                decider.full_name_ar,
            )
            .join(Contract, Contract.id == ApprovalRequest.contract_id)
            .join(Lead, Lead.id == Contract.lead_id)
            .join(Contact, Contact.id == Contract.contact_id)
            .join(Unit, Unit.id == Contract.unit_id)
            .join(Building, Building.id == Unit.building_id)
            .join(Project, Project.id == Unit.project_id)
            .join(requester, requester.id == ApprovalRequest.requested_by_id)
            .outerjoin(decider, decider.id == ApprovalRequest.decided_by_id)
            .outerjoin(agent, agent.id == Lead.assigned_to_id),
        )

    @staticmethod
    def _approval_out(row: Any, principal: Principal, limit: Decimal) -> ApprovalOut:
        request: ApprovalRequest = row[0]
        number, list_price, discount, net, requested_by, decided_by = row[11:17]
        needs = {
            ApprovalKind.CONTRACT_DISCOUNT: Permission.CONTRACTS_APPROVE_DISCOUNT,
            ApprovalKind.CONTRACT_CANCELLATION: Permission.CONTRACTS_APPROVE_CANCELLATION,
            ApprovalKind.CONTRACT_TRANSFER: Permission.CONTRACTS_APPROVE_TRANSFER,
        }[request.kind]
        within = (
            request.kind is not ApprovalKind.CONTRACT_DISCOUNT
            or (request.required_discount_pct or Decimal(0)) <= limit
        )
        can_decide = (
            request.status is ApprovalStatus.PENDING
            and principal.can(needs)
            and request.requested_by_id != principal.id
            and within
        )
        return ApprovalOut.model_validate(request).model_copy(
            update={
                **_context(row[:11]),
                "contract_number": number,
                "list_price": list_price,
                "discount_amount": discount,
                "net_price": net,
                "requested_by_name": requested_by,
                "decided_by_name": decided_by,
                "can_decide": can_decide,
            }
        )

    async def approval_detail(self, principal: Principal, approval_id: uuid.UUID) -> ApprovalOut:
        stmt = _scoped(self._approval_select(), principal).where(ApprovalRequest.id == approval_id)
        row = (await self.session.execute(stmt.execution_options(populate_existing=True))).first()
        if row is None:
            raise _not_found("Approval request", ErrorCode.APPROVAL_NOT_FOUND)
        return self._approval_out(row, principal, await discount_limit(self.session, principal))

    async def _pending_request(
        self, principal: Principal, approval_id: uuid.UUID, version: int
    ) -> tuple[ApprovalRequest, Contract]:
        found = await self.session.scalar(
            _scoped(
                select(ApprovalRequest)
                .join(Contract, Contract.id == ApprovalRequest.contract_id)
                .join(Lead, Lead.id == Contract.lead_id)
                .where(ApprovalRequest.id == approval_id),
                principal,
            )
        )
        if found is None:
            raise _not_found("Approval request", ErrorCode.APPROVAL_NOT_FOUND)
        contract = await self.visible_contract(principal, found.contract_id, lock=True)
        request = await self.session.scalar(
            select(ApprovalRequest)
            .where(ApprovalRequest.id == approval_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        assert request is not None
        check_version(request.version, version)
        if request.kind is not ApprovalKind.CONTRACT_DISCOUNT:
            raise Conflict(
                "Decide this request on its cancellation or transfer",
                code=ErrorCode.APPROVAL_KIND_MISMATCH,
                extra={"kind": request.kind.value},
            )
        if request.status is not ApprovalStatus.PENDING:
            raise Conflict(
                "This request has already been decided", code=ErrorCode.APPROVAL_NOT_PENDING,
                extra={"status": request.status.value},
            )  # fmt: skip
        if request.requested_by_id == principal.id:
            raise PermissionDenied(
                "You can't approve your own request", code=ErrorCode.APPROVAL_OWN_REQUEST
            )
        return request, contract

    async def approve(
        self, principal: Principal, approval_id: uuid.UUID, data: ApprovalDecision
    ) -> ApprovalRequest:
        request, contract = await self._pending_request(principal, approval_id, data.version)
        limit = await discount_limit(self.session, principal)
        required = request.required_discount_pct or Decimal(0)
        if required > limit:
            raise PermissionDenied(
                "This discount is above your approval limit",
                code=ErrorCode.APPROVAL_OVER_LIMIT,
                extra={"limit": str(limit), "required": str(required)},
            )
        self._decide(request, principal, ApprovalStatus.APPROVED, data.notes)
        contract.discount_approval_id = request.id
        if contract.status is ContractStatus.PENDING_APPROVAL:
            contract.status = ContractStatus.DRAFT
        await self.session.flush()
        await about_contract(
            self.session, Kind.DISCOUNT_APPROVED, contract,
            to=(request.requested_by_id,), actor_id=principal.id,
        )  # fmt: skip
        return request

    async def reject(
        self, principal: Principal, approval_id: uuid.UUID, data: ApprovalRejection
    ) -> ApprovalRequest:
        request, contract = await self._pending_request(principal, approval_id, data.version)
        self._decide(request, principal, ApprovalStatus.REJECTED, data.notes)
        # Remembered on the contract: nobody signs this discount until it changes.
        contract.discount_approval_id = request.id
        if contract.status is ContractStatus.PENDING_APPROVAL:
            contract.status = ContractStatus.DRAFT
        await self.session.flush()
        await about_contract(
            self.session, Kind.DISCOUNT_REJECTED, contract,
            to=(request.requested_by_id,), actor_id=principal.id,
        )  # fmt: skip
        return request

    @staticmethod
    def _decide(
        request: ApprovalRequest, principal: Principal, status: ApprovalStatus, notes: str | None
    ) -> None:
        request.status = status
        request.decided_by_id = principal.id
        request.decided_at = utcnow()
        request.decision_notes = notes

    # ================= a lead's and a unit's sale =================

    async def lead_sales(self, principal: Principal, lead_id: uuid.UUID) -> LeadSales:
        await self.leads.visible(principal, lead_id)
        holds = await self.session.execute(
            _context_select(UnitHold, Lead.contact_id)
            .where(UnitHold.lead_id == lead_id)
            .order_by(UnitHold.created_at.desc())
        )
        reservations = await self.session.execute(
            self._reservation_select()
            .where(Reservation.lead_id == lead_id)
            .order_by(Reservation.created_at.desc())
        )
        contracts = await self.session.execute(
            self._contract_select()
            .where(Contract.lead_id == lead_id)
            .order_by(Contract.created_at.desc())
        )
        return LeadSales(
            holds=[self.hold_out(r) for r in holds],
            reservations=[self.reservation_out(r) for r in reservations],
            contracts=[self.contract_out(r) for r in contracts],
        )

    async def unit_occupancy(self, principal: Principal, unit_id: uuid.UUID) -> OccupancyOut | None:
        row = await occupancy(self.session, unit_id)
        if row is None:
            return None
        clause = lead_clause(principal)
        visible = clause is None or (
            await self.session.scalar(select(Lead.id).where(Lead.id == row.lead_id, clause))
            is not None
        )
        out = OccupancyOut(unit_id=unit_id, stage=row.stage, since=row.since, visible=visible)
        if not visible:
            return out
        lead_row = (
            await self.session.execute(
                select(Contact.full_name_ar, Contact.full_name_en, User.full_name_ar)
                .select_from(Lead)
                .join(Contact, Contact.id == row.contact_id)
                .outerjoin(User, User.id == Lead.assigned_to_id)
                .where(Lead.id == row.lead_id)
            )
        ).first()
        out.lead_id = row.lead_id
        if lead_row is not None:
            out.contact_name_ar, out.contact_name_en, out.agent_name = lead_row
        if row.contract_id is not None:
            out.contract = (
                await self.contract_detail(principal, row.contract_id)
                if principal.can(Permission.CONTRACTS_READ)
                else None
            )
        if row.reservation_id is not None:
            out.reservation = await self.reservation_detail(principal, row.reservation_id)
        if row.hold_id is not None and row.stage is UnitStatus.ON_HOLD:
            out.hold = await self.hold_detail(principal, row.hold_id)
        return out
