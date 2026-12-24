"""Cancellation, transfer (تنازل) and handover of signed contracts (PLAN.md §2.4, Phase 8).

Every operation locks in the sales order (lead → unit → contract, then the request row) and
runs in the caller's transaction, so what the approver sees is what gets applied:

- **cancellation** (change 1): a request snapshots the money received and the deduction;
  the contract waits in ``cancellation_pending`` (no new receipts) until a Sales Director
  approves. Approval cancels the contract and its open installments and charges, cancels or
  claws back the broker commission, frees the unit and closes the lead as lost. Finance
  then pays the refund out in one or more negative payments.
- **transfer** (change 2): approval closes the current owners' period and opens the new
  owners' from the effective date; the plan, the remaining installments and the commission
  stay as they are, and the fee becomes a contract charge.
- **handover**: the unit becomes ``delivered``, which wins over ``sold`` and ``contracted``.
"""

from __future__ import annotations

import builtins
import uuid
from datetime import date, datetime, time
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.deps import Principal
from app.core.clock import CAIRO, cairo_today, to_cairo, utcnow
from app.core.editing import check_version
from app.core.errors import Conflict, ErrorCode, NotFound, PermissionDenied, ValidationFailed
from app.core.pagination import Page, PageParams, Sorter, make_page, paginate_rows
from app.core.permissions import Permission
from app.db.audit import record
from app.modules.activities.models import Activity, ActivityType
from app.modules.audit.models import AuditAction
from app.modules.brokers.models import Commission, CommissionStatus
from app.modules.contacts.models import Contact
from app.modules.documents.models import Document, DocumentKind
from app.modules.finance.ledger import CLOSED_INSTALLMENT, Ledger, lock_contract_chain
from app.modules.finance.models import (
    ChargeKind,
    ChargeStatus,
    ChequeStatus,
    ContractCharge,
    InstallmentStatus,
    Payment,
    PaymentKind,
    PaymentMethod,
)
from app.modules.inventory.models import Unit, UnitStatus
from app.modules.leads.models import Lead, LeadStage
from app.modules.leads.scope import lead_clause
from app.modules.lifecycle.models import (
    EFFECTIVE_CANCELLATION,
    CancellationReason,
    CancellationStatus,
    ContractCancellation,
    ContractTransfer,
    TransferStatus,
)
from app.modules.lifecycle.refunds import lock_cancellation, sync_refunded
from app.modules.lifecycle.schemas import (
    CancellationApprove,
    CancellationDetail,
    CancellationOut,
    CancellationQuote,
    CancellationReasonCreate,
    CancellationReasonUpdate,
    CancellationRefundCreate,
    CancellationReject,
    CancellationRequest,
    CancellationWithdraw,
    ContractLifecycle,
    HandoverCreate,
    RefundOut,
    TransferDecision,
    TransferOut,
    TransferParty,
    TransferQuote,
    TransferReject,
    TransferRequest,
)
from app.modules.notifications.catalog import EntityType, Kind
from app.modules.notifications.events import about_contract
from app.modules.notifications.facts import company_names
from app.modules.notifications.facts import names as name_pair
from app.modules.pipeline.models import LostReason
from app.modules.pipeline.stages import move
from app.modules.sales.core import next_number, occupancy, occupy, vacate
from app.modules.sales.models import (
    ApprovalKind,
    ApprovalRequest,
    ApprovalStatus,
    Contract,
    ContractParty,
    ContractStatus,
)
from app.modules.sales.schemas import PartyIn
from app.modules.sales.service import SalesService, _context
from app.modules.settings.registry import TransferFee
from app.modules.settings.service import SettingsService
from app.modules.users.models import User

ZERO = Decimal(0)
CENT = Decimal("0.01")
HUNDRED = Decimal(100)
CONTRACT_CANCELLED = "contract_cancelled"  # the system lost reason (migration 0005)

CANCELLATION_SORTER = Sorter(
    {
        "requested_at": ContractCancellation.requested_at,
        "effective_at": ContractCancellation.effective_at,
        "refund_amount": ContractCancellation.refund_amount,
    },
    default="-requested_at",
    tiebreaker=ContractCancellation.id,
)
TRANSFER_SORTER = Sorter(
    {
        "requested_at": ContractTransfer.requested_at,
        "effective_date": ContractTransfer.effective_date,
        "transfer_number": ContractTransfer.transfer_number,
    },
    default="-requested_at",
    tiebreaker=ContractTransfer.id,
)


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def split_refund(total_paid: Decimal, penalty_pct: Decimal) -> tuple[Decimal, Decimal]:
    """(penalty_amount, refund_amount) for a deduction of ``penalty_pct`` % of the money
    received; the two always add up to ``total_paid``."""
    penalty = min(money(total_paid * penalty_pct / HUNDRED), total_paid)
    return penalty, total_paid - penalty


def pct_of(part: Decimal, whole: Decimal) -> Decimal:
    if whole <= 0:
        return ZERO
    return (part * HUNDRED / whole).quantize(CENT, rounding=ROUND_HALF_UP)


def transfer_fee(policy: TransferFee, net_price: Decimal) -> Decimal:
    if policy.mode == "fixed":
        return money(policy.value)
    return money(net_price * policy.value / HUNDRED)


def _blocked(code: ErrorCode, message: str, **extra: Any) -> Conflict:
    return Conflict(message, code=code, extra=extra or None)


_BLOCK_MESSAGES = {
    ErrorCode.CONTRACT_NOT_SIGNED: "Only a signed contract can be changed this way",
    ErrorCode.CONTRACT_CANCELLATION_PENDING: "A cancellation is waiting for a decision",
    ErrorCode.CONTRACT_HANDED_OVER: "The unit was handed over; the contract can't be cancelled",
    ErrorCode.TRANSFER_PENDING: "A transfer of this contract is waiting for a decision",
    ErrorCode.CHEQUES_PENDING: "Clear or bounce the contract's pending cheques first",
    ErrorCode.TRANSFER_ARREARS: "Overdue installments must be paid before a transfer",
}


def _raise_blocker(code: str | None) -> None:
    if code is not None:
        error = ErrorCode(code)
        raise _blocked(error, _BLOCK_MESSAGES[error])


def _status_block(contract: Contract) -> str | None:
    if contract.status is ContractStatus.CANCELLATION_PENDING:
        return ErrorCode.CONTRACT_CANCELLATION_PENDING.value
    if contract.status is not ContractStatus.SIGNED:
        return ErrorCode.CONTRACT_NOT_SIGNED.value
    return None


class LifecycleService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.sales = SalesService(session)
        self.ledger = Ledger(session)
        self.settings = SettingsService(session)

    # ================= shared reading =================

    async def received(self, contract_id: uuid.UUID) -> Decimal:
        """Money actually held on the contract: cleared (or non-cheque) receipts and their
        reversals. Pending and bounced cheques don't count, nor do refunds."""
        value = await self.session.scalar(
            select(func.coalesce(func.sum(Payment.amount), 0)).where(
                Payment.contract_id == contract_id,
                Payment.cancellation_id.is_(None),
                Payment.kind.in_([PaymentKind.RECEIPT, PaymentKind.REVERSAL]),
                or_(Payment.cheque_status.is_(None), Payment.cheque_status == ChequeStatus.CLEARED),
            )
        )
        return Decimal(value or 0)

    async def _pending_cheques(self, contract_id: uuid.UUID) -> int:
        value = await self.session.scalar(
            select(func.count()).where(
                Payment.contract_id == contract_id,
                Payment.cheque_status == ChequeStatus.PENDING,
            )
        )
        return int(value or 0)

    async def _pending_transfer(self, contract_id: uuid.UUID) -> ContractTransfer | None:
        found: ContractTransfer | None = await self.session.scalar(
            select(ContractTransfer).where(
                ContractTransfer.contract_id == contract_id,
                ContractTransfer.status == TransferStatus.PENDING_APPROVAL,
            )
        )
        return found

    async def _document(
        self, contract: Contract, document_id: uuid.UUID | None, kinds: tuple[DocumentKind, ...]
    ) -> None:
        if document_id is None:
            return
        document = await self.session.scalar(
            select(Document).where(Document.id == document_id, Document.contract_id == contract.id)
        )
        if document is None:
            raise NotFound("Document not found", code=ErrorCode.DOCUMENT_NOT_FOUND)
        if document.kind not in kinds:
            raise ValidationFailed(
                "Choose a document of the right type", code=ErrorCode.DOCUMENT_TYPE_INVALID,
                extra={"field": "document_id"},
            )  # fmt: skip

    async def _pending_approval(
        self, *, cancellation_id: uuid.UUID | None = None, transfer_id: uuid.UUID | None = None
    ) -> ApprovalRequest:
        stmt = select(ApprovalRequest).where(ApprovalRequest.status == ApprovalStatus.PENDING)
        if cancellation_id is not None:
            stmt = stmt.where(ApprovalRequest.cancellation_id == cancellation_id)
        else:
            stmt = stmt.where(ApprovalRequest.transfer_id == transfer_id)
        return (
            await self.session.scalars(
                stmt.with_for_update().execution_options(populate_existing=True)
            )
        ).one()

    @staticmethod
    def _decide(
        request: ApprovalRequest, actor: uuid.UUID, status: ApprovalStatus, notes: str | None
    ) -> None:
        request.status = status
        request.decided_by_id = actor
        request.decided_at = utcnow()
        request.decision_notes = notes

    @staticmethod
    def _not_own(request: ApprovalRequest, principal: Principal) -> None:
        if request.requested_by_id == principal.id:
            raise PermissionDenied(
                "You can't decide your own request", code=ErrorCode.APPROVAL_OWN_REQUEST
            )

    # ================= cancellation reasons =================

    async def reasons(self, *, include_inactive: bool = False) -> builtins.list[CancellationReason]:
        stmt = select(CancellationReason).order_by(
            CancellationReason.sort_order, CancellationReason.name_ar
        )
        if not include_inactive:
            stmt = stmt.where(CancellationReason.is_active.is_(True))
        return list(await self.session.scalars(stmt))

    async def _reason(self, reason_id: uuid.UUID, *, lock: bool = False) -> CancellationReason:
        stmt = select(CancellationReason).where(CancellationReason.id == reason_id)
        if lock:
            stmt = stmt.with_for_update()
        reason: CancellationReason | None = await self.session.scalar(stmt)
        if reason is None:
            raise NotFound(
                "Cancellation reason not found", code=ErrorCode.CANCELLATION_REASON_NOT_FOUND
            )
        return reason

    async def _reason_name_free(self, name_ar: str, exclude: uuid.UUID | None = None) -> None:
        stmt = select(CancellationReason.id).where(
            func.lower(CancellationReason.name_ar) == name_ar.lower()
        )
        if exclude is not None:
            stmt = stmt.where(CancellationReason.id != exclude)
        if await self.session.scalar(stmt) is not None:
            raise Conflict(
                "A reason with this name already exists", code=ErrorCode.CODE_TAKEN,
                extra={"field": "name_ar"},
            )  # fmt: skip

    async def create_reason(self, data: CancellationReasonCreate) -> CancellationReason:
        await self._reason_name_free(data.name_ar)
        reason = CancellationReason(
            name_ar=data.name_ar, name_en=data.name_en, sort_order=data.sort_order
        )
        self.session.add(reason)
        await self.session.flush()
        return reason

    async def update_reason(
        self, reason_id: uuid.UUID, data: CancellationReasonUpdate
    ) -> CancellationReason:
        reason = await self._reason(reason_id, lock=True)
        check_version(reason.version, data.version)
        fields = data.model_fields_set - {"version"}
        if "name_ar" in fields:
            if data.name_ar is None:
                raise ValidationFailed("name_ar can't be empty", extra={"field": "name_ar"})
            await self._reason_name_free(data.name_ar, exclude=reason.id)
            reason.name_ar = data.name_ar
        if "name_en" in fields:
            reason.name_en = data.name_en
        if "sort_order" in fields and data.sort_order is not None:
            reason.sort_order = data.sort_order
        if "is_active" in fields and data.is_active is not None:
            reason.is_active = data.is_active
        await self.session.flush()
        return reason

    # ================= cancellation =================

    async def cancellation_blocker(self, contract: Contract) -> str | None:
        """Why a cancellation can't be asked for now (an error code), or None."""
        blocked = _status_block(contract)
        if blocked is not None:
            return blocked
        if contract.handed_over_at is not None:
            return ErrorCode.CONTRACT_HANDED_OVER.value
        if await self._pending_transfer(contract.id) is not None:
            return ErrorCode.TRANSFER_PENDING.value
        if await self._pending_cheques(contract.id):
            return ErrorCode.CHEQUES_PENDING.value
        return None

    async def _default_penalty(self, contract: Contract) -> Decimal:
        value = await self.settings.for_project("cancellation_penalty_pct", contract.project_id)
        return Decimal(value).quantize(CENT)

    async def quote_cancellation(
        self, principal: Principal, contract_id: uuid.UUID
    ) -> CancellationQuote:
        contract = await self.sales.visible_contract(principal, contract_id)
        total = await self.received(contract.id)
        pct = await self._default_penalty(contract)
        penalty, refund = split_refund(total, pct)
        return CancellationQuote(
            total_paid=total,
            penalty_pct=pct,
            penalty_amount=penalty,
            refund_amount=refund,
            pending_cheques=await self._pending_cheques(contract.id),
            blocked_reason=await self.cancellation_blocker(contract),
        )

    async def request_cancellation(
        self, principal: Principal, contract_id: uuid.UUID, data: CancellationRequest
    ) -> ContractCancellation:
        await self.sales.visible_contract(principal, contract_id)
        contract, _, _ = await lock_contract_chain(self.session, contract_id)
        check_version(contract.version, data.contract_version)
        _raise_blocker(await self.cancellation_blocker(contract))
        reason = await self._reason(data.reason_id)
        if not reason.is_active:
            raise ValidationFailed(
                "This reason is no longer in use", code=ErrorCode.CANCELLATION_REASON_NOT_FOUND,
                extra={"field": "reason_id"},
            )  # fmt: skip
        await self._document(contract, data.document_id, (DocumentKind.CANCELLATION,))
        total = await self.received(contract.id)
        pct = (
            data.penalty_pct
            if data.penalty_pct is not None
            else await self._default_penalty(contract)
        )
        penalty, refund = split_refund(total, pct)
        cancellation = ContractCancellation(
            contract_id=contract.id,
            reason_id=reason.id,
            reason_notes=data.reason_notes,
            total_paid=total,
            penalty_pct=pct,
            penalty_amount=penalty,
            refund_amount=refund,
            requested_by_id=principal.id,
            document_id=data.document_id,
        )
        self.session.add(cancellation)
        await self.session.flush()
        self.session.add(
            ApprovalRequest(
                kind=ApprovalKind.CONTRACT_CANCELLATION,
                contract_id=contract.id,
                cancellation_id=cancellation.id,
                payload={
                    "total_paid": str(total),
                    "penalty_pct": str(pct),
                    "refund_amount": str(refund),
                },
                requested_by_id=principal.id,
                request_notes=data.reason_notes,
            )
        )
        contract.status = ContractStatus.CANCELLATION_PENDING
        record(
            self.session, AuditAction.STATE_CHANGE, "contracts", contract.id,
            before={"status": "signed"},
            after={"status": "cancellation_pending", "cancellation_id": str(cancellation.id)},
            reason=reason.name_ar,
        )  # fmt: skip
        await self.session.flush()
        await about_contract(
            self.session, Kind.CANCELLATION_REQUESTED, contract, actor_id=principal.id
        )
        return cancellation

    async def _visible_cancellation(
        self, principal: Principal, cancellation_id: uuid.UUID
    ) -> ContractCancellation:
        stmt = (
            select(ContractCancellation)
            .join(Contract, Contract.id == ContractCancellation.contract_id)
            .join(Lead, Lead.id == Contract.lead_id)
            .where(ContractCancellation.id == cancellation_id)
        )
        found: ContractCancellation | None = await self.session.scalar(
            self.sales_scope(stmt, principal)
        )
        if found is None:
            raise NotFound("Cancellation not found", code=ErrorCode.CANCELLATION_NOT_FOUND)
        return found

    @staticmethod
    def sales_scope(stmt: Select[Any], principal: Principal) -> Select[Any]:
        clause = lead_clause(principal)
        return stmt if clause is None else stmt.where(clause)

    async def _lock_pending_cancellation(
        self, principal: Principal, cancellation_id: uuid.UUID, version: int
    ) -> tuple[ContractCancellation, Contract, Unit, Lead]:
        found = await self._visible_cancellation(principal, cancellation_id)
        contract, unit, lead = await lock_contract_chain(self.session, found.contract_id)
        cancellation = await lock_cancellation(self.session, cancellation_id)
        check_version(cancellation.version, version)
        if cancellation.status is not CancellationStatus.PENDING_APPROVAL:
            raise Conflict(
                "This cancellation has already been decided",
                code=ErrorCode.CANCELLATION_NOT_PENDING,
                extra={"status": cancellation.status.value},
            )
        return cancellation, contract, unit, lead

    async def approve_cancellation(
        self, principal: Principal, cancellation_id: uuid.UUID, data: CancellationApprove
    ) -> ContractCancellation:
        cancellation, contract, unit, lead = await self._lock_pending_cancellation(
            principal, cancellation_id, data.version
        )
        request = await self._pending_approval(cancellation_id=cancellation.id)
        self._not_own(request, principal)
        now = utcnow()
        self._settle_amounts(cancellation, await self.received(contract.id), data)
        cancellation.status = CancellationStatus.APPROVED
        cancellation.effective_at = now
        if cancellation.refund_amount == 0:
            cancellation.status = CancellationStatus.REFUNDED
            cancellation.refunded_at = now
        self._decide(request, principal.id, ApprovalStatus.APPROVED, data.notes)
        reason = await self._reason(cancellation.reason_id)
        why = (
            f"{reason.name_ar}: {cancellation.reason_notes}"
            if cancellation.reason_notes
            else (reason.name_ar)
        )
        contract.status = ContractStatus.CANCELLED
        contract.cancelled_at = now
        contract.cancel_reason = why[:300]
        await self._close_schedule(contract)
        await self._close_commission(contract, now)
        await vacate(self.session, unit)
        if lead.unit_id == unit.id:
            lead.unit_id = None
        lost = await self.session.scalar(
            select(LostReason.id).where(LostReason.code == CONTRACT_CANCELLED)
        )
        move(
            self.session, lead, LeadStage.LOST, actor_id=principal.id, system=True,
            lost_reason_id=lost, lost_notes=why[:300], note=contract.contract_number,
        )  # fmt: skip
        record(
            self.session, AuditAction.STATE_CHANGE, "contracts", contract.id,
            before={"status": "cancellation_pending"},
            after={"status": "cancelled", "refund_amount": str(cancellation.refund_amount),
                   "penalty_amount": str(cancellation.penalty_amount)},
            reason=why[:300],
        )  # fmt: skip
        await self.session.flush()
        await about_contract(
            self.session, Kind.CANCELLATION_APPROVED, contract,
            to=(cancellation.requested_by_id,), actor_id=principal.id,
            amount=cancellation.refund_amount,
        )  # fmt: skip
        if cancellation.refund_amount > 0:
            await about_contract(
                self.session, Kind.REFUND_DUE, contract,
                actor_id=principal.id, amount=cancellation.refund_amount,
            )  # fmt: skip
        return cancellation

    @staticmethod
    def _settle_amounts(
        cancellation: ContractCancellation, total: Decimal, data: CancellationApprove
    ) -> None:
        """Re-read the money received and apply the approver's deduction, if they changed it."""
        if data.refund_amount is not None:
            if data.refund_amount > total:
                raise ValidationFailed(
                    "The refund can't be more than the money received",
                    code=ErrorCode.REFUND_TOO_LARGE,
                    extra={"field": "refund_amount", "max": str(total)},
                )
            refund = data.refund_amount
            penalty = total - refund
            pct = pct_of(penalty, total)
        else:
            pct = data.penalty_pct if data.penalty_pct is not None else cancellation.penalty_pct
            penalty, refund = split_refund(total, pct)
        cancellation.total_paid = total
        cancellation.penalty_pct = pct
        cancellation.penalty_amount = penalty
        cancellation.refund_amount = refund

    async def _close_schedule(self, contract: Contract) -> None:
        """Unpaid installments and open charges stop being owed."""
        for inst in await self.ledger.installments(contract.id, lock=True):
            if inst.status not in CLOSED_INSTALLMENT and inst.status is not InstallmentStatus.PAID:
                inst.status = InstallmentStatus.CANCELLED
        for charge in await self.ledger.charges(contract.id, lock=True):
            if charge.status is ChargeStatus.OPEN:
                charge.status = ChargeStatus.CANCELLED
        await self.session.flush()

    async def _close_commission(self, contract: Contract, now: datetime) -> None:
        commission = await self.session.scalar(
            select(Commission)
            .where(Commission.contract_id == contract.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if commission is None:
            return
        before = commission.status
        if before in (
            CommissionStatus.PENDING,
            CommissionStatus.ELIGIBLE,
            CommissionStatus.APPROVED,
        ):
            commission.status = CommissionStatus.CANCELLED
            commission.cancelled_at = now
            commission.cancel_reason = f"contract cancelled ({contract.contract_number})"
        elif before is CommissionStatus.PAID:
            commission.status = CommissionStatus.CLAWBACK_DUE
            commission.clawback_due_at = now
        else:
            return
        record(
            self.session, AuditAction.STATE_CHANGE, "commissions", commission.id,
            before={"status": before.value}, after={"status": commission.status.value},
            reason=f"contract cancelled ({contract.contract_number})",
        )  # fmt: skip
        await self.session.flush()
        await about_contract(
            self.session,
            Kind.COMMISSION_CLAWBACK_DUE
            if commission.status is CommissionStatus.CLAWBACK_DUE
            else Kind.COMMISSION_CANCELLED,
            contract,
            entity=(EntityType.COMMISSION, commission.id),
            amount=commission.amount,
            **await company_names(self.session, commission.broker_company_id),
        )

    async def reject_cancellation(
        self, principal: Principal, cancellation_id: uuid.UUID, data: CancellationReject
    ) -> ContractCancellation:
        cancellation, contract, _, _ = await self._lock_pending_cancellation(
            principal, cancellation_id, data.version
        )
        request = await self._pending_approval(cancellation_id=cancellation.id)
        self._not_own(request, principal)
        self._decide(request, principal.id, ApprovalStatus.REJECTED, data.notes)
        cancellation.status = CancellationStatus.REJECTED
        self._back_to_signed(contract, "rejected", data.notes)
        await self.session.flush()
        await about_contract(
            self.session, Kind.CANCELLATION_REJECTED, contract,
            to=(cancellation.requested_by_id,), actor_id=principal.id,
        )  # fmt: skip
        return cancellation

    async def withdraw_cancellation(
        self, principal: Principal, cancellation_id: uuid.UUID, data: CancellationWithdraw
    ) -> ContractCancellation:
        cancellation, contract, _, _ = await self._lock_pending_cancellation(
            principal, cancellation_id, data.version
        )
        if cancellation.requested_by_id != principal.id and not principal.can(
            Permission.CONTRACTS_APPROVE_CANCELLATION
        ):
            raise PermissionDenied("Only the requester can withdraw this request")
        request = await self._pending_approval(cancellation_id=cancellation.id)
        self._decide(request, principal.id, ApprovalStatus.WITHDRAWN, data.reason)
        cancellation.status = CancellationStatus.WITHDRAWN
        self._back_to_signed(contract, "withdrawn", data.reason)
        await self.session.flush()
        return cancellation

    def _back_to_signed(self, contract: Contract, how: str, notes: str | None) -> None:
        contract.status = ContractStatus.SIGNED
        record(
            self.session, AuditAction.STATE_CHANGE, "contracts", contract.id,
            before={"status": "cancellation_pending"},
            after={"status": "signed", "cancellation": how}, reason=notes,
        )  # fmt: skip

    async def record_refund(
        self, principal: Principal, cancellation_id: uuid.UUID, data: CancellationRefundCreate
    ) -> Payment:
        found = await self._visible_cancellation(principal, cancellation_id)
        cancellation = await lock_cancellation(self.session, found.id)
        if cancellation.status is not CancellationStatus.APPROVED:
            raise Conflict(
                "Refunds are recorded on an approved cancellation that still owes money",
                code=ErrorCode.REFUND_NOT_ALLOWED,
                extra={"status": cancellation.status.value},
            )
        owed = cancellation.refund_amount - cancellation.refunded_amount
        if data.amount > owed:
            raise ValidationFailed(
                "This is more than the refund still owed", code=ErrorCode.REFUND_TOO_LARGE,
                extra={"field": "amount", "max": str(owed)},
            )  # fmt: skip
        today = cairo_today()
        paid_on = data.paid_on or today
        if paid_on > today:
            raise ValidationFailed("This date is in the future", extra={"field": "paid_on"})
        contract = await self.session.get(Contract, cancellation.contract_id)
        assert contract is not None
        cheque = data.method is PaymentMethod.CHEQUE
        refund = Payment(
            receipt_number=await next_number(self.session, "P", utcnow()),
            kind=PaymentKind.REFUND,
            contact_id=contract.contact_id,
            contract_id=contract.id,
            cancellation_id=cancellation.id,
            amount=-data.amount,
            paid_on=paid_on,
            method=data.method,
            bank_reference=data.bank_reference,
            cheque_number=data.cheque_number if cheque else None,
            cheque_bank=data.cheque_bank if cheque else None,
            recorded_by_id=principal.id,
            notes=data.notes,
        )
        self.session.add(refund)
        await self.session.flush()
        record(
            self.session, AuditAction.CREATE, "payments", refund.id,
            after={"kind": "refund", "amount": str(-data.amount),
                   "cancellation_id": str(cancellation.id)},
        )  # fmt: skip
        await sync_refunded(self.session, cancellation)
        return refund

    # ---------------- cancellation reading ----------------

    def _cancellation_select(self) -> Select[Any]:
        requester, decider = aliased(User), aliased(User)
        return (
            self.sales._contract_select()
            .add_columns(
                ContractCancellation,
                CancellationReason.name_ar,
                CancellationReason.name_en,
                requester.full_name_ar,
                ApprovalRequest.id,
                decider.full_name_ar,
                ApprovalRequest.decided_at,
                ApprovalRequest.decision_notes,
            )
            .join(ContractCancellation, ContractCancellation.contract_id == Contract.id)
            .join(CancellationReason, CancellationReason.id == ContractCancellation.reason_id)
            .join(requester, requester.id == ContractCancellation.requested_by_id)
            .outerjoin(ApprovalRequest, ApprovalRequest.cancellation_id == ContractCancellation.id)
            .outerjoin(decider, decider.id == ApprovalRequest.decided_by_id)
        )

    @staticmethod
    def _cancellation_out(row: Any) -> CancellationOut:
        contract: Contract = row[0]
        (cancellation, reason_ar, reason_en, requester, approval_id, decider, decided_at,
         decision_notes) = row[11:]  # fmt: skip
        return CancellationOut.model_validate(cancellation).model_copy(
            update={
                **_context(row[:11]),
                "contract_number": contract.contract_number,
                "reason_name_ar": reason_ar,
                "reason_name_en": reason_en,
                "requested_by_name": requester,
                "approval_id": approval_id,
                "decided_by_name": decider,
                "decided_at": decided_at,
                "decision_notes": decision_notes,
            }
        )

    async def list_cancellations(
        self,
        principal: Principal,
        params: PageParams,
        sort: str | None,
        *,
        status: builtins.list[CancellationStatus] | None = None,
        project_id: uuid.UUID | None = None,
        contract_id: uuid.UUID | None = None,
    ) -> Page[CancellationOut]:
        stmt = self.sales_scope(self._cancellation_select(), principal)
        if status:
            stmt = stmt.where(ContractCancellation.status.in_(status))
        if project_id is not None:
            stmt = stmt.where(Contract.project_id == project_id)
        if contract_id is not None:
            stmt = stmt.where(Contract.id == contract_id)
        rows, total = await paginate_rows(
            self.session, stmt, params, CANCELLATION_SORTER.parse(sort)
        )
        return make_page([self._cancellation_out(r) for r in rows], total, params)

    async def cancellation_detail(
        self, principal: Principal, cancellation_id: uuid.UUID
    ) -> CancellationDetail:
        stmt = self.sales_scope(self._cancellation_select(), principal).where(
            ContractCancellation.id == cancellation_id
        )
        row = (await self.session.execute(stmt.execution_options(populate_existing=True))).first()
        if row is None:
            raise NotFound("Cancellation not found", code=ErrorCode.CANCELLATION_NOT_FOUND)
        out = self._cancellation_out(row)
        pending = out.status is CancellationStatus.PENDING_APPROVAL
        can_approve = principal.can(Permission.CONTRACTS_APPROVE_CANCELLATION)
        return CancellationDetail(
            **out.model_dump(),
            refunds=await self._refunds(out.id),
            can_decide=pending and can_approve and out.requested_by_id != principal.id,
            can_withdraw=pending and (out.requested_by_id == principal.id or can_approve),
            can_refund=out.status is CancellationStatus.APPROVED
            and principal.can(Permission.PAYMENTS_RECORD),
        )

    async def _refunds(self, cancellation_id: uuid.UUID) -> builtins.list[RefundOut]:
        recorder, reversal = aliased(User), aliased(Payment)
        rows = await self.session.execute(
            select(Payment, recorder.full_name_ar, reversal.id)
            .outerjoin(recorder, recorder.id == Payment.recorded_by_id)
            .outerjoin(reversal, reversal.reversal_of_id == Payment.id)
            .where(Payment.cancellation_id == cancellation_id)
            .order_by(Payment.paid_on, Payment.created_at)
        )
        return [
            RefundOut.model_validate(p).model_copy(
                update={"recorded_by_name": name, "reversed_by_id": rev}
            )
            for p, name, rev in rows
        ]

    # ================= transfer =================

    async def _overdue(self, contract: Contract) -> Decimal:
        grace = int(await self.settings.get("overdue_grace_days"))
        today = cairo_today()
        total = ZERO
        for inst in await self.ledger.installments(contract.id):
            if inst.status in CLOSED_INSTALLMENT or inst.paid_amount >= inst.amount:
                continue
            if (today - inst.due_date).days > grace:
                total += inst.amount - inst.paid_amount
        return total

    async def transfer_blocker(self, contract: Contract) -> str | None:
        blocked = _status_block(contract)
        if blocked is not None:
            return blocked
        if await self._pending_transfer(contract.id) is not None:
            return ErrorCode.TRANSFER_PENDING.value
        if await self.settings.get("transfer_requires_no_arrears") and (
            await self._overdue(contract) > 0
        ):
            return ErrorCode.TRANSFER_ARREARS.value
        return None

    async def _fee_policy(self, contract: Contract) -> TransferFee:
        policy = await self.settings.for_project("transfer_fee", contract.project_id)
        assert isinstance(policy, TransferFee)
        return policy

    async def quote_transfer(self, principal: Principal, contract_id: uuid.UUID) -> TransferQuote:
        contract = await self.sales.visible_contract(principal, contract_id)
        policy = await self._fee_policy(contract)
        return TransferQuote(
            transfer_fee=transfer_fee(policy, contract.net_price),
            fee_mode=policy.mode,
            fee_value=policy.value,
            remaining_balance=await self.ledger.outstanding(contract.id),
            overdue_amount=await self._overdue(contract),
            blocked_reason=await self.transfer_blocker(contract),
        )

    async def _current_parties(
        self, contract_id: uuid.UUID, *, lock: bool = False
    ) -> builtins.list[ContractParty]:
        stmt = (
            select(ContractParty)
            .where(ContractParty.contract_id == contract_id, ContractParty.valid_to.is_(None))
            .order_by(ContractParty.is_primary.desc(), ContractParty.created_at)
        )
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return list(await self.session.scalars(stmt))

    async def _names(
        self, ids: builtins.list[uuid.UUID]
    ) -> dict[uuid.UUID, tuple[str, str | None]]:
        rows = await self.session.execute(
            select(Contact.id, Contact.full_name_ar, Contact.full_name_en).where(
                Contact.id.in_(ids)
            )
        )
        return {cid: (ar or "", en) for cid, ar, en in rows}

    async def _new_parties(
        self, given: builtins.list[PartyIn], current: builtins.list[ContractParty]
    ) -> builtins.list[dict[str, Any]]:
        ids = [p.contact_id for p in given]
        if len(set(ids)) != len(ids) or sum(p.share_pct for p in given) != HUNDRED:
            raise ValidationFailed(
                "Each buyer once, and shares adding up to 100%",
                code=ErrorCode.PARTY_SHARES_INVALID, extra={"field": "parties"},
            )  # fmt: skip
        names = await self._names(ids)
        if set(names) != set(ids):
            raise NotFound("Contact not found", code=ErrorCode.CONTACT_NOT_FOUND)
        now_owners = {(p.contact_id, p.share_pct) for p in current}
        if {(p.contact_id, p.share_pct) for p in given} == now_owners:
            raise ValidationFailed(
                "The new buyers are the same as the current owners",
                code=ErrorCode.TRANSFER_SAME_BUYERS, extra={"field": "parties"},
            )  # fmt: skip
        return [
            {
                "contact_id": str(p.contact_id),
                "share_pct": str(p.share_pct),
                "is_primary": i == 0,
                "name_ar": names[p.contact_id][0],
                "name_en": names[p.contact_id][1],
            }
            for i, p in enumerate(given)
        ]

    @staticmethod
    def _check_effective(
        effective: date, contract: Contract, current: builtins.list[ContractParty]
    ) -> None:
        earliest = max([contract.contract_date, *(p.valid_from for p in current)])
        if effective < earliest or effective > cairo_today():
            raise ValidationFailed(
                "The transfer date must be between the current ownership's start and today",
                code=ErrorCode.TRANSFER_DATE_INVALID,
                extra={"field": "effective_date", "min": earliest.isoformat()},
            )

    async def request_transfer(
        self, principal: Principal, contract_id: uuid.UUID, data: TransferRequest
    ) -> ContractTransfer:
        await self.sales.visible_contract(principal, contract_id)
        contract, unit, lead = await lock_contract_chain(self.session, contract_id)
        check_version(contract.version, data.contract_version)
        await self.ledger.refresh(contract, unit, lead)  # overdue statuses as of today
        _raise_blocker(await self.transfer_blocker(contract))
        current = await self._current_parties(contract.id)
        to_parties = await self._new_parties(data.parties, current)
        self._check_effective(data.effective_date, contract, current)
        await self._document(contract, data.document_id, (DocumentKind.TRANSFER,))
        fee = data.transfer_fee
        if fee is None:
            fee = transfer_fee(await self._fee_policy(contract), contract.net_price)
        names = await self._names([p.contact_id for p in current])
        transfer = ContractTransfer(
            transfer_number=await next_number(self.session, "T", utcnow()),
            contract_id=contract.id,
            from_parties=[
                {
                    "contact_id": str(p.contact_id),
                    "share_pct": str(p.share_pct),
                    "is_primary": p.is_primary,
                    "name_ar": names.get(p.contact_id, ("", None))[0],
                    "name_en": names.get(p.contact_id, ("", None))[1],
                }
                for p in current
            ],
            to_parties=to_parties,
            transfer_fee=fee,
            remaining_balance=await self.ledger.outstanding(contract.id),
            effective_date=data.effective_date,
            document_id=data.document_id,
            requested_by_id=principal.id,
            notes=data.notes,
        )
        self.session.add(transfer)
        await self.session.flush()
        self.session.add(
            ApprovalRequest(
                kind=ApprovalKind.CONTRACT_TRANSFER,
                contract_id=contract.id,
                transfer_id=transfer.id,
                payload={"transfer_fee": str(fee), "to_parties": to_parties},
                requested_by_id=principal.id,
                request_notes=data.notes,
            )
        )
        await self.session.flush()
        first = to_parties[0]
        await about_contract(
            self.session, Kind.TRANSFER_REQUESTED, contract, actor_id=principal.id,
            transfer=transfer.transfer_number,
            **name_pair("new_client", first.get("name_ar"), first.get("name_en")),
        )  # fmt: skip
        return transfer

    async def _visible_transfer(
        self, principal: Principal, transfer_id: uuid.UUID
    ) -> ContractTransfer:
        stmt = (
            select(ContractTransfer)
            .join(Contract, Contract.id == ContractTransfer.contract_id)
            .join(Lead, Lead.id == Contract.lead_id)
            .where(ContractTransfer.id == transfer_id)
        )
        found: ContractTransfer | None = await self.session.scalar(
            self.sales_scope(stmt, principal)
        )
        if found is None:
            raise NotFound("Transfer not found", code=ErrorCode.TRANSFER_NOT_FOUND)
        return found

    async def _lock_pending_transfer(
        self, principal: Principal, transfer_id: uuid.UUID, version: int
    ) -> tuple[ContractTransfer, Contract, Unit, Lead]:
        found = await self._visible_transfer(principal, transfer_id)
        contract, unit, lead = await lock_contract_chain(self.session, found.contract_id)
        transfer = (
            await self.session.scalars(
                select(ContractTransfer)
                .where(ContractTransfer.id == transfer_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).one()
        check_version(transfer.version, version)
        if transfer.status is not TransferStatus.PENDING_APPROVAL:
            raise Conflict(
                "This transfer has already been decided", code=ErrorCode.TRANSFER_NOT_PENDING,
                extra={"status": transfer.status.value},
            )  # fmt: skip
        return transfer, contract, unit, lead

    async def approve_transfer(
        self, principal: Principal, transfer_id: uuid.UUID, data: TransferDecision
    ) -> ContractTransfer:
        transfer, contract, unit, lead = await self._lock_pending_transfer(
            principal, transfer_id, data.version
        )
        request = await self._pending_approval(transfer_id=transfer.id)
        self._not_own(request, principal)
        _raise_blocker(_status_block(contract))
        await self.ledger.refresh(contract, unit, lead)
        if await self.settings.get("transfer_requires_no_arrears") and (
            await self._overdue(contract) > 0
        ):
            _raise_blocker(ErrorCode.TRANSFER_ARREARS.value)
        current = await self._current_parties(contract.id, lock=True)
        self._check_effective(transfer.effective_date, contract, current)
        transfer.remaining_balance = await self.ledger.outstanding(contract.id)
        await self._move_ownership(contract, unit, transfer, current)
        if transfer.transfer_fee > 0:
            self.session.add(
                ContractCharge(
                    contract_id=contract.id,
                    kind=ChargeKind.TRANSFER_FEE,
                    transfer_id=transfer.id,
                    description=f"رسوم تنازل {transfer.transfer_number}",
                    due_date=transfer.effective_date,
                    amount=transfer.transfer_fee,
                )
            )
        transfer.status = TransferStatus.COMPLETED
        transfer.completed_at = utcnow()
        self._decide(request, principal.id, ApprovalStatus.APPROVED, data.notes)
        await self.session.flush()
        await self.ledger.refresh(contract, unit, lead)  # the fee may reopen "fully paid"
        self._timeline_notes(contract, transfer)
        record(
            self.session, AuditAction.STATE_CHANGE, "contract_transfers", transfer.id,
            before={"status": "pending_approval", "contact_id": str(lead.contact_id)},
            after={"status": "completed", "contact_id": str(contract.contact_id)},
            reason=data.notes,
        )  # fmt: skip
        await self.session.flush()
        await self._tell_requester(Kind.TRANSFER_COMPLETED, transfer, contract, principal)
        return transfer

    async def _tell_requester(
        self, kind: Kind, transfer: ContractTransfer, contract: Contract, principal: Principal
    ) -> None:
        first = transfer.to_parties[0]
        await about_contract(
            self.session, kind, contract, to=(transfer.requested_by_id,), actor_id=principal.id,
            transfer=transfer.transfer_number,
            **name_pair("new_client", first.get("name_ar"), first.get("name_en")),
        )  # fmt: skip

    async def _move_ownership(
        self,
        contract: Contract,
        unit: Unit,
        transfer: ContractTransfer,
        current: builtins.list[ContractParty],
    ) -> None:
        for party in current:
            party.valid_to = transfer.effective_date
        await self.session.flush()  # the "one current row per buyer" index is partial
        new_primary: uuid.UUID | None = None
        for item in transfer.to_parties:
            contact_id = uuid.UUID(item["contact_id"])
            if item["is_primary"]:
                new_primary = contact_id
            self.session.add(
                ContractParty(
                    contract_id=contract.id,
                    contact_id=contact_id,
                    share_pct=Decimal(item["share_pct"]),
                    is_primary=bool(item["is_primary"]),
                    valid_from=transfer.effective_date,
                    transfer_id=transfer.id,
                )
            )
        assert new_primary is not None
        contract.contact_id = new_primary
        row = await occupancy(self.session, unit.id, lock=True)
        if row is not None:
            row.contact_id = new_primary
        await self.session.flush()

    def _timeline_notes(self, contract: Contract, transfer: ContractTransfer) -> None:
        """A note on every buyer's timeline, old and new (their leads may be closed)."""
        old = ", ".join(p.get("name_ar") or "" for p in transfer.from_parties)
        new = ", ".join(p.get("name_ar") or "" for p in transfer.to_parties)
        contacts = {p["contact_id"] for p in [*transfer.from_parties, *transfer.to_parties]}
        for contact_id in sorted(contacts):
            self.session.add(
                Activity(
                    type=ActivityType.NOTE,
                    contact_id=uuid.UUID(contact_id),
                    subject=f"تنازل عن العقد {contract.contract_number}",
                    body=f"{transfer.transfer_number}: من {old} إلى {new}",
                    occurred_at=utcnow(),
                    meta={
                        "event": "contract_transfer",
                        "contract_id": str(contract.id),
                        "transfer_id": str(transfer.id),
                    },
                )
            )

    async def reject_transfer(
        self, principal: Principal, transfer_id: uuid.UUID, data: TransferReject
    ) -> ContractTransfer:
        transfer, contract, _, _ = await self._lock_pending_transfer(
            principal, transfer_id, data.version
        )
        request = await self._pending_approval(transfer_id=transfer.id)
        self._not_own(request, principal)
        self._decide(request, principal.id, ApprovalStatus.REJECTED, data.notes)
        transfer.status = TransferStatus.REJECTED
        await self.session.flush()
        await self._tell_requester(Kind.TRANSFER_REJECTED, transfer, contract, principal)
        return transfer

    async def withdraw_transfer(
        self, principal: Principal, transfer_id: uuid.UUID, data: TransferDecision
    ) -> ContractTransfer:
        transfer, _, _, _ = await self._lock_pending_transfer(principal, transfer_id, data.version)
        if transfer.requested_by_id != principal.id and not principal.can(
            Permission.CONTRACTS_APPROVE_TRANSFER
        ):
            raise PermissionDenied("Only the requester can withdraw this request")
        request = await self._pending_approval(transfer_id=transfer.id)
        self._decide(request, principal.id, ApprovalStatus.WITHDRAWN, data.notes)
        transfer.status = TransferStatus.WITHDRAWN
        await self.session.flush()
        return transfer

    # ---------------- transfer reading ----------------

    def _transfer_select(self) -> Select[Any]:
        requester, decider = aliased(User), aliased(User)
        return (
            self.sales._contract_select()
            .add_columns(
                ContractTransfer,
                requester.full_name_ar,
                ApprovalRequest.id,
                decider.full_name_ar,
                ApprovalRequest.decided_at,
                ApprovalRequest.decision_notes,
            )
            .join(ContractTransfer, ContractTransfer.contract_id == Contract.id)
            .join(requester, requester.id == ContractTransfer.requested_by_id)
            .outerjoin(ApprovalRequest, ApprovalRequest.transfer_id == ContractTransfer.id)
            .outerjoin(decider, decider.id == ApprovalRequest.decided_by_id)
        )

    @staticmethod
    def _transfer_out(row: Any, principal: Principal) -> TransferOut:
        contract: Contract = row[0]
        transfer: ContractTransfer
        transfer, requester, approval_id, decider, decided_at, decision_notes = row[11:]
        pending = transfer.status is TransferStatus.PENDING_APPROVAL
        can_approve = principal.can(Permission.CONTRACTS_APPROVE_TRANSFER)
        return TransferOut(
            id=transfer.id,
            transfer_number=transfer.transfer_number,
            contract_id=transfer.contract_id,
            contract_number=contract.contract_number,
            from_parties=[TransferParty.model_validate(p) for p in transfer.from_parties],
            to_parties=[TransferParty.model_validate(p) for p in transfer.to_parties],
            transfer_fee=transfer.transfer_fee,
            remaining_balance=transfer.remaining_balance,
            effective_date=transfer.effective_date,
            document_id=transfer.document_id,
            status=transfer.status,
            requested_by_id=transfer.requested_by_id,
            requested_by_name=requester,
            requested_at=transfer.requested_at,
            completed_at=transfer.completed_at,
            notes=transfer.notes,
            approval_id=approval_id,
            decided_by_name=decider,
            decided_at=decided_at,
            decision_notes=decision_notes,
            can_decide=pending and can_approve and transfer.requested_by_id != principal.id,
            can_withdraw=pending and (transfer.requested_by_id == principal.id or can_approve),
            version=transfer.version,
            **_context(row[:11]),
        )

    async def list_transfers(
        self,
        principal: Principal,
        params: PageParams,
        sort: str | None,
        *,
        status: builtins.list[TransferStatus] | None = None,
        project_id: uuid.UUID | None = None,
        contract_id: uuid.UUID | None = None,
    ) -> Page[TransferOut]:
        stmt = self.sales_scope(self._transfer_select(), principal)
        if status:
            stmt = stmt.where(ContractTransfer.status.in_(status))
        if project_id is not None:
            stmt = stmt.where(Contract.project_id == project_id)
        if contract_id is not None:
            stmt = stmt.where(Contract.id == contract_id)
        rows, total = await paginate_rows(self.session, stmt, params, TRANSFER_SORTER.parse(sort))
        return make_page([self._transfer_out(r, principal) for r in rows], total, params)

    async def transfer_detail(self, principal: Principal, transfer_id: uuid.UUID) -> TransferOut:
        stmt = self.sales_scope(self._transfer_select(), principal).where(
            ContractTransfer.id == transfer_id
        )
        row = (await self.session.execute(stmt.execution_options(populate_existing=True))).first()
        if row is None:
            raise NotFound("Transfer not found", code=ErrorCode.TRANSFER_NOT_FOUND)
        return self._transfer_out(row, principal)

    # ================= handover =================

    @staticmethod
    def handover_blocker(contract: Contract) -> str | None:
        blocked = _status_block(contract)
        if blocked is not None:
            return blocked
        if contract.handed_over_at is not None:
            return ErrorCode.CONTRACT_HANDED_OVER.value
        return None

    async def handover(
        self, principal: Principal, contract_id: uuid.UUID, data: HandoverCreate
    ) -> Contract:
        await self.sales.visible_contract(principal, contract_id)
        contract, unit, lead = await lock_contract_chain(self.session, contract_id)
        check_version(contract.version, data.contract_version)
        blocked = self.handover_blocker(contract)
        if blocked == ErrorCode.CONTRACT_HANDED_OVER.value:
            raise _blocked(ErrorCode.CONTRACT_HANDED_OVER, "This unit was already handed over")
        _raise_blocker(blocked)
        today = cairo_today()
        on = data.handed_over_on or today
        signed_on = to_cairo(contract.signed_at).date() if contract.signed_at else today
        if on > today or on < signed_on:
            raise ValidationFailed(
                "The handover date must be between the signing date and today",
                extra={"field": "handed_over_on", "min": signed_on.isoformat()},
            )
        await self._document(contract, data.document_id, (DocumentKind.HANDOVER,))
        now = utcnow()
        contract.handed_over_at = now if on == today else datetime.combine(on, time(12), CAIRO)
        contract.handed_over_by_id = principal.id
        contract.handover_document_id = data.document_id
        contract.handover_notes = data.notes
        await occupy(
            self.session, unit, UnitStatus.DELIVERED, lead,
            contact_id=contract.contact_id, reservation_id=contract.reservation_id,
            contract_id=contract.id,
        )  # fmt: skip
        record(
            self.session, AuditAction.STATE_CHANGE, "contracts", contract.id,
            before={"handed_over_at": None},
            after={"handed_over_at": contract.handed_over_at.isoformat(), "unit": "delivered"},
            reason=data.notes,
        )  # fmt: skip
        await self.session.flush()
        await about_contract(
            self.session, Kind.CONTRACT_HANDED_OVER, contract, actor_id=principal.id
        )
        return contract

    # ================= the contract page =================

    async def contract_lifecycle(
        self, principal: Principal, contract_id: uuid.UUID
    ) -> ContractLifecycle:
        contract = await self.sales.visible_contract(principal, contract_id)
        cancellations = await self.list_cancellations(
            principal, PageParams(page=1, size=100), "-requested_at", contract_id=contract.id
        )
        current = next(
            (
                c
                for c in cancellations.items
                if c.status in (CancellationStatus.PENDING_APPROVAL, *EFFECTIVE_CANCELLATION)
            ),
            None,
        )
        transfers = await self.list_transfers(
            principal, PageParams(page=1, size=100), "-requested_at", contract_id=contract.id
        )
        handed_by = (
            await self.session.scalar(
                select(User.full_name_ar).where(User.id == contract.handed_over_by_id)
            )
            if contract.handed_over_by_id
            else None
        )
        cancel_block = await self.cancellation_blocker(contract)
        transfer_block = await self.transfer_blocker(contract)
        handover_block = self.handover_blocker(contract)
        return ContractLifecycle(
            contract_id=contract.id,
            contract_status=contract.status.value,
            handed_over_at=contract.handed_over_at,
            handed_over_by_name=handed_by,
            handover_document_id=contract.handover_document_id,
            handover_notes=contract.handover_notes,
            fully_paid_at=contract.fully_paid_at,
            cancellation=(
                await self.cancellation_detail(principal, current.id) if current else None
            ),
            past_cancellations=[
                c for c in cancellations.items if current is None or c.id != current.id
            ],
            transfers=transfers.items,
            can_request_cancellation=principal.can(Permission.CONTRACTS_REQUEST_CANCELLATION)
            and cancel_block is None,
            can_request_transfer=principal.can(Permission.CONTRACTS_REQUEST_TRANSFER)
            and transfer_block is None,
            can_handover=principal.can(Permission.CONTRACTS_HANDOVER) and handover_block is None,
            cancellation_blocked_reason=cancel_block,
            transfer_blocked_reason=transfer_block,
            handover_blocked_reason=handover_block,
        )
