"""Payment plans, payments, refunds, cheques, charges, statements and collections (Phase 6).

Money follows the contract's data scope (an agent sees the payments of their own clients) and
every change that touches allocations locks lead → unit → contract first, like the sales
services, so the fully-paid → sold move can't race a reversal.
"""

from __future__ import annotations

import builtins
import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.deps import Principal
from app.core.arabic import ar_normalize, like_pattern
from app.core.clock import cairo_today, utcnow
from app.core.editing import check_version, soft_delete
from app.core.errors import Conflict, ErrorCode, NotFound, ValidationFailed
from app.core.pagination import Page, PageParams, Sorter, make_page, paginate_rows
from app.core.permissions import Permission
from app.db.audit import record
from app.modules.audit.models import AuditAction
from app.modules.contacts.models import Contact, ContactPhone
from app.modules.finance import plans
from app.modules.finance.ledger import (
    CLOSED_INSTALLMENT,
    LIVE_CONTRACT,
    Ledger,
    charge_status,
    counts,
    lock_contract_chain,
)
from app.modules.finance.models import (
    ChargeKind,
    ChargeStatus,
    ChequeStatus,
    ContractCharge,
    Installment,
    InstallmentKind,
    InstallmentStatus,
    Payment,
    PaymentAllocation,
    PaymentKind,
    PaymentMethod,
    PaymentPlanTemplate,
    PaymentPlanTemplateItem,
)
from app.modules.finance.schedule import ScheduleError, generate, share
from app.modules.finance.schemas import (
    AllocationOut,
    ChargeCreate,
    ChargeOut,
    ChargeWaive,
    ChequeAction,
    CollectionRow,
    CollectionsSummary,
    InstallmentOut,
    LineOut,
    PaymentCreate,
    PaymentDetail,
    PaymentOut,
    PaymentReverse,
    PlanOut,
    PlanPreview,
    PlanPreviewOut,
    PlanSet,
    RefundCreate,
    Statement,
    StatementParty,
    StatementTotals,
    TemplateCreate,
    TemplateItemIn,
    TemplateItemOut,
    TemplateOut,
    TemplatePreview,
    TemplateUpdate,
)
from app.modules.inventory.models import Building, Project, Unit
from app.modules.leads.models import Lead
from app.modules.leads.scope import lead_clause
from app.modules.lifecycle.refunds import lock_cancellation, sync_refunded
from app.modules.notifications.catalog import Kind
from app.modules.notifications.events import about_contract
from app.modules.sales.core import next_number
from app.modules.sales.models import (
    OPEN_CONTRACT_STATUSES,
    Contract,
    ContractStatus,
    Reservation,
    ReservationStatus,
)
from app.modules.sales.service import SalesService
from app.modules.settings.service import SettingsService
from app.modules.users.models import User

ZERO = Decimal(0)

TEMPLATE_SORTER = Sorter(
    {"name": PaymentPlanTemplate.name_ar, "created_at": PaymentPlanTemplate.created_at},
    default="name",
    tiebreaker=PaymentPlanTemplate.id,
)
PAYMENT_SORTER = Sorter(
    {
        "paid_on": Payment.paid_on,
        "created_at": Payment.created_at,
        "amount": Payment.amount,
        "receipt_number": Payment.receipt_number,
        "cheque_due_date": Payment.cheque_due_date,
    },
    default="-created_at",
    tiebreaker=Payment.id,
)
COLLECTION_SORTER = Sorter(
    {
        "due_date": Installment.due_date,
        "amount": Installment.amount,
        "outstanding": Installment.amount - Installment.paid_amount,
    },
    default="due_date",
    tiebreaker=Installment.id,
)


def _not_found(what: str, code: ErrorCode) -> NotFound:
    return NotFound(f"{what} not found", code=code)


def _not_future(value: date, today: date, field: str) -> None:
    if value > today:
        raise ValidationFailed(
            "This date is in the future", code=ErrorCode.VALIDATION_FAILED,
            extra={"field": field},
        )  # fmt: skip


def _scoped(stmt: Select[Any], principal: Principal) -> Select[Any]:
    clause = lead_clause(principal)
    return stmt if clause is None else stmt.where(clause)


def _phone() -> Any:
    return (
        select(ContactPhone.phone_e164)
        .where(ContactPhone.contact_id == Contact.id, ContactPhone.deleted_at.is_(None))
        .order_by(ContactPhone.is_primary.desc(), ContactPhone.created_at)
        .limit(1)
        .correlate(Contact)
        .scalar_subquery()
    )


def _search(stmt: Select[Any], q: str | None, *numbers: Any) -> Select[Any]:
    if not q or not q.strip():
        return stmt
    term = q.strip()
    by_name = and_(
        *(Contact.search_text.like(like_pattern(w), "\\") for w in ar_normalize(term).split())
    )
    by_number = [column.ilike(like_pattern(term), "\\") for column in numbers]
    return stmt.where(or_(*by_number, by_name))


class FinanceService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.sales = SalesService(session)
        self.ledger = Ledger(session)
        self.settings = SettingsService(session)

    # ================= templates =================

    async def _template_out(self, template: PaymentPlanTemplate) -> TemplateOut:
        out = TemplateOut.model_validate(template)
        out.items = [
            TemplateItemOut.model_validate(i)
            for i in await plans.template_items(self.session, template.id)
        ]
        if template.project_id is not None:
            project = await self.session.get(Project, template.project_id)
            if project is not None:
                out.project_name_ar, out.project_name_en = project.name_ar, project.name_en
        return out

    async def list_templates(
        self,
        params: PageParams,
        sort: str | None,
        *,
        project_id: uuid.UUID | None = None,
        active: bool | None = None,
        q: str | None = None,
    ) -> Page[TemplateOut]:
        stmt: Select[Any] = select(PaymentPlanTemplate)
        if project_id is not None:
            # What a contract in this project can use: its own plans and the global ones.
            stmt = stmt.where(
                or_(
                    PaymentPlanTemplate.project_id == project_id,
                    PaymentPlanTemplate.project_id.is_(None),
                )
            )
        if active is not None:
            stmt = stmt.where(PaymentPlanTemplate.is_active.is_(active))
        if q and q.strip():
            pattern = like_pattern(q.strip())
            stmt = stmt.where(
                or_(
                    PaymentPlanTemplate.name_ar.ilike(pattern, "\\"),
                    PaymentPlanTemplate.name_en.ilike(pattern, "\\"),
                )
            )
        rows, total = await paginate_rows(self.session, stmt, params, TEMPLATE_SORTER.parse(sort))
        return make_page([await self._template_out(r[0]) for r in rows], total, params)

    async def _template(self, template_id: uuid.UUID) -> PaymentPlanTemplate:
        template = await self.session.get(PaymentPlanTemplate, template_id)
        if template is None or template.deleted_at is not None:
            raise _not_found("Payment plan", ErrorCode.PLAN_TEMPLATE_NOT_FOUND)
        return template

    async def template_detail(self, template_id: uuid.UUID) -> TemplateOut:
        return await self._template_out(await self._template(template_id))

    def _check_template(
        self, template: PaymentPlanTemplate, items: builtins.list[TemplateItemIn]
    ) -> None:
        """Run the generator on a sample price so a broken template fails now, not later
        on a contract."""
        shape = plans.shape(
            template,
            [
                PaymentPlanTemplateItem(
                    seq=n + 1, kind=i.kind, pct=i.pct, offset_months=i.offset_months
                )
                for n, i in enumerate(items)
            ],
        )
        try:
            generate(shape, Decimal(1_000_000), ZERO, date(2030, 1, 1))
        except ScheduleError as exc:
            raise ValidationFailed(
                f"This payment plan doesn't work: {exc}", code=ErrorCode.PLAN_INVALID,
                extra={"reason": str(exc)},
            ) from exc  # fmt: skip

    def _set_items(
        self, template: PaymentPlanTemplate, items: builtins.list[TemplateItemIn]
    ) -> None:
        for n, item in enumerate(items):
            self.session.add(
                PaymentPlanTemplateItem(
                    template_id=template.id,
                    seq=n + 1,
                    kind=item.kind,
                    pct=item.pct,
                    offset_months=item.offset_months,
                    label_ar=item.label_ar,
                    label_en=item.label_en,
                )
            )

    async def _ensure_name_free(
        self, project_id: uuid.UUID | None, name: str, exclude: uuid.UUID | None = None
    ) -> None:
        stmt = select(PaymentPlanTemplate.id).where(
            PaymentPlanTemplate.name_ar == name,
            PaymentPlanTemplate.project_id.is_(None)
            if project_id is None
            else PaymentPlanTemplate.project_id == project_id,
        )
        if exclude is not None:
            stmt = stmt.where(PaymentPlanTemplate.id != exclude)
        if await self.session.scalar(stmt.limit(1)) is not None:
            raise Conflict(
                "A payment plan with this name already exists", code=ErrorCode.CODE_TAKEN,
                extra={"field": "name_ar"},
            )  # fmt: skip

    async def create_template(self, data: TemplateCreate) -> PaymentPlanTemplate:
        if data.project_id is not None and await self.session.get(Project, data.project_id) is None:
            raise _not_found("Project", ErrorCode.PROJECT_NOT_FOUND)
        await self._ensure_name_free(data.project_id, data.name_ar)
        template = PaymentPlanTemplate(**data.model_dump(exclude={"items"}))
        self._check_template(template, data.items)
        self.session.add(template)
        await self.session.flush()
        self._set_items(template, data.items)
        await self.session.flush()
        return template

    async def update_template(
        self, template_id: uuid.UUID, data: TemplateUpdate
    ) -> PaymentPlanTemplate:
        template = await self._template(template_id)
        check_version(template.version, data.version)
        fields = data.model_fields_set - {"version", "items"}
        changes = {name: getattr(data, name) for name in fields}
        for name, value in changes.items():
            if value is None and name not in ("name_en", "frequency", "notes"):
                raise ValidationFailed(f"{name} can't be empty", extra={"field": name})
        if changes.get("name_ar") is not None:
            await self._ensure_name_free(template.project_id, changes["name_ar"], template.id)
        current = await plans.template_items(self.session, template.id)
        items = (
            data.items
            if data.items is not None
            else [
                TemplateItemIn(kind=i.kind, pct=i.pct, offset_months=i.offset_months,
                               label_ar=i.label_ar, label_en=i.label_en)
                for i in current
            ]
        )  # fmt: skip
        # Check the result on a detached copy, so a refused change leaves nothing behind.
        merged = {
            column.key: getattr(template, column.key)
            for column in PaymentPlanTemplate.__table__.columns
            if column.key in TemplateUpdate.model_fields or column.key == "plan_type"
        }
        self._check_template(PaymentPlanTemplate(**(merged | changes)), items)
        for name, value in changes.items():
            setattr(template, name, value)
        if data.items is not None:
            for item in current:
                soft_delete(item, None)
            await self.session.flush()
            self._set_items(template, data.items)
        await self.session.flush()
        return template

    async def delete_template(self, template_id: uuid.UUID, version: int, actor: uuid.UUID) -> None:
        """Contracts keep their own copy of the plan, so a used template can go too."""
        template = await self._template(template_id)
        check_version(template.version, version)
        soft_delete(template, actor)
        await self.session.flush()

    async def preview_template(
        self, template_id: uuid.UUID, data: TemplatePreview
    ) -> PlanPreviewOut:
        template = await self._template(template_id)
        items = await plans.template_items(self.session, template.id)
        maintenance = data.maintenance
        if maintenance == 0 and template.maintenance_deposit_pct > 0:
            maintenance = share(data.net_price, template.maintenance_deposit_pct)
        try:
            lines = generate(
                plans.shape(template, items), data.net_price, maintenance, data.start_date
            )
        except ScheduleError as exc:
            raise ValidationFailed(
                f"This payment plan doesn't work: {exc}", code=ErrorCode.PLAN_INVALID,
                extra={"reason": str(exc)},
            ) from exc  # fmt: skip
        return self._preview(data.net_price, maintenance, lines)

    @staticmethod
    def _preview(net: Decimal, maintenance: Decimal, lines: builtins.list[Any]) -> PlanPreviewOut:
        return PlanPreviewOut(
            net_price=net,
            maintenance=maintenance,
            total=sum((ln.amount for ln in lines), ZERO),
            lines=[
                LineOut(seq=ln.seq, kind=ln.kind, due_date=ln.due_date, amount=ln.amount,
                        label=ln.label)
                for ln in lines
            ],
        )  # fmt: skip

    # ================= contract plans =================

    async def preview_plan(
        self, principal: Principal, contract_id: uuid.UUID, data: PlanPreview
    ) -> PlanPreviewOut:
        contract = await self.sales.visible_contract(principal, contract_id)
        template = await plans.usable_template(self.session, data.template_id, contract.project_id)
        lines, _, maintenance = await plans.lines_from_template(
            self.session, contract, template, data.start_date
        )
        return self._preview(contract.net_price, maintenance, lines)

    async def set_plan(self, principal: Principal, contract_id: uuid.UUID, data: PlanSet) -> None:
        contract = await self.sales.visible_contract(principal, contract_id, lock=True)
        check_version(contract.version, data.version)
        if contract.status not in OPEN_CONTRACT_STATUSES:
            raise Conflict(
                "The payment plan is fixed once the contract is signed",
                code=ErrorCode.PLAN_FROZEN, extra={"status": contract.status.value},
            )  # fmt: skip
        if data.template_id is not None:
            template = await plans.usable_template(
                self.session, data.template_id, contract.project_id
            )
            lines, items, maintenance = await plans.lines_from_template(
                self.session, contract, template, data.start_date
            )
            if maintenance != contract.maintenance_deposit:
                contract.maintenance_deposit = maintenance
            await plans.store(
                self.session, contract, lines, data.start_date, template,
                plans.snapshot(template, items),
            )  # fmt: skip
        else:
            assert data.lines is not None
            lines = plans.explicit_lines(
                contract, [(ln.kind, ln.due_date, ln.amount, ln.label) for ln in data.lines]
            )
            await plans.store(self.session, contract, lines, data.start_date, None, None)
        # The contract's version moves with its plan, so a stale screen can't sign it.
        contract.updated_at = utcnow()
        await self.session.flush()

    # ================= statement =================

    async def _payments_for(self, contract: Contract) -> builtins.list[Any]:
        owner = Payment.contract_id == contract.id
        if contract.reservation_id is not None:
            owner = or_(owner, Payment.reservation_id == contract.reservation_id)
        recorder = aliased(User)
        rows = await self.session.execute(
            select(Payment, recorder.full_name_ar)
            .outerjoin(recorder, recorder.id == Payment.recorded_by_id)
            .where(owner)
            .order_by(Payment.paid_on, Payment.created_at)
            .execution_options(populate_existing=True)
        )
        return list(rows.all())

    async def _allocated_by_payment(
        self, payment_ids: builtins.list[uuid.UUID]
    ) -> dict[uuid.UUID, Decimal]:
        if not payment_ids:
            return {}
        rows = await self.session.execute(
            select(PaymentAllocation.payment_id, func.sum(PaymentAllocation.amount))
            .where(PaymentAllocation.payment_id.in_(payment_ids))
            .group_by(PaymentAllocation.payment_id)
        )
        return {p: Decimal(a) for p, a in rows}

    def _payment_out(
        self,
        payment: Payment,
        recorder: str | None,
        allocated: dict[uuid.UUID, Decimal],
        reversed_by: dict[uuid.UUID, uuid.UUID],
    ) -> PaymentOut:
        out = PaymentOut.model_validate(payment)
        out.recorded_by_name = recorder
        out.allocated = allocated.get(payment.id, ZERO)
        out.reversed_by_id = reversed_by.get(payment.id)
        return out

    @staticmethod
    def _charge_out(
        charge: ContractCharge, seqs: dict[uuid.UUID, int], names: dict[uuid.UUID, str]
    ) -> ChargeOut:
        out = ChargeOut.model_validate(charge)
        out.installment_seq = seqs.get(charge.installment_id) if charge.installment_id else None
        out.waived_by_name = names.get(charge.waived_by_id) if charge.waived_by_id else None
        return out

    async def statement(self, principal: Principal, contract_id: uuid.UUID) -> Statement:
        detail = await self.sales.contract_detail(principal, contract_id)
        contract = await self.session.get(Contract, contract_id)
        assert contract is not None
        today = cairo_today()
        plan = await self.ledger.plan(contract.id)
        installments = await self.ledger.installments(contract.id)
        charges = await self.ledger.charges(contract.id)
        payment_rows = await self._payments_for(contract)
        payments = [p for p, _ in payment_rows]
        allocated = await self._allocated_by_payment([p.id for p in payments])
        reversed_by = {p.reversal_of_id: p.id for p in payments if p.reversal_of_id}
        seqs = {i.id: i.seq for i in installments}
        waivers = {c.waived_by_id for c in charges if c.waived_by_id}
        names: dict[uuid.UUID, str] = {}
        if waivers:
            for uid, name in await self.session.execute(
                select(User.id, User.full_name_ar).where(User.id.in_(waivers))
            ):
                names[uid] = name
        penalty_by_inst: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
        for c in charges:
            if (
                c.kind is ChargeKind.LATE_PENALTY
                and c.status is ChargeStatus.OPEN
                and c.installment_id
            ):
                penalty_by_inst[c.installment_id] += c.outstanding

        inst_out = []
        for inst in installments:
            row = InstallmentOut.model_validate(inst)
            row.penalty_outstanding = penalty_by_inst[inst.id]
            inst_out.append(row)
        open_inst = [i for i in installments if i.status not in CLOSED_INSTALLMENT]
        open_charges = [c for c in charges if c.status is ChargeStatus.OPEN]
        penalties = sum(
            (c.outstanding for c in open_charges if c.kind is ChargeKind.LATE_PENALTY), ZERO
        )
        other_charges = sum(
            (c.outstanding for c in open_charges if c.kind is not ChargeKind.LATE_PENALTY), ZERO
        )
        upcoming = [i for i in open_inst if i.outstanding > 0 and i.due_date >= today]
        credit = sum(
            (
                p.amount - allocated.get(p.id, ZERO)
                for p in payments
                if p.kind is PaymentKind.RECEIPT
                and p.id not in reversed_by
                and p.contract_id == contract.id
                and counts(p)
                and not (p.cheque_status is ChequeStatus.PENDING and allocated.get(p.id) is None)
            ),
            ZERO,
        )
        totals = StatementTotals(
            plan_total=plan.total_amount if plan else ZERO,
            paid=sum((i.paid_amount for i in installments), ZERO)
            + sum((c.paid_amount for c in charges), ZERO),
            outstanding=sum((i.outstanding for i in open_inst), ZERO) + penalties + other_charges,
            overdue=sum(
                (i.outstanding for i in open_inst if i.status is InstallmentStatus.OVERDUE), ZERO
            ),
            penalties_outstanding=penalties,
            charges_outstanding=other_charges,
            credit=credit,
            pending_cheques=sum(
                (p.amount for p in payments if p.cheque_status is ChequeStatus.PENDING), ZERO
            ),
            next_due_date=upcoming[0].due_date if upcoming else None,
            next_due_amount=upcoming[0].outstanding if upcoming else None,
        )
        plan_out = None
        if plan is not None:
            plan_out = PlanOut.model_validate(plan)
            snap = plan.template_snapshot or {}
            plan_out.template_name_ar = snap.get("name_ar")
            plan_out.template_name_en = snap.get("name_en")
        live = contract.status in LIVE_CONTRACT
        return Statement(
            contract_id=contract.id,
            contract_number=contract.contract_number,
            contract_status=contract.status,
            contract_date=contract.contract_date,
            signed_at=contract.signed_at,
            fully_paid_at=contract.fully_paid_at,
            project_name_ar=detail.project_name_ar,
            project_name_en=detail.project_name_en,
            building_code=detail.building_code,
            unit_code=detail.unit_code,
            client_name_ar=detail.contact_name_ar,
            client_name_en=detail.contact_name_en,
            client_phone=detail.contact_phone,
            parties=[
                StatementParty(
                    name_ar=p.contact_name_ar or "",
                    name_en=p.contact_name_en,
                    share_pct=p.share_pct,
                    valid_from=p.valid_from,
                )
                for p in detail.parties
                if p.valid_to is None
            ],
            former_parties=[
                StatementParty(
                    name_ar=p.contact_name_ar or "",
                    name_en=p.contact_name_en,
                    share_pct=p.share_pct,
                    valid_from=p.valid_from,
                    valid_to=p.valid_to,
                )
                for p in detail.parties
                if p.valid_to is not None
            ],
            list_price=contract.list_price,
            discount_amount=contract.discount_amount,
            net_price=contract.net_price,
            maintenance_deposit=contract.maintenance_deposit,
            plan=plan_out,
            installments=inst_out,
            charges=[self._charge_out(c, seqs, names) for c in charges],
            payments=[self._payment_out(p, r, allocated, reversed_by) for p, r in payment_rows],
            totals=totals,
            as_of=today,
            can_edit_plan=principal.can(Permission.CONTRACTS_MANAGE)
            and contract.status in OPEN_CONTRACT_STATUSES,
            can_record=principal.can(Permission.PAYMENTS_RECORD)
            and contract.status is ContractStatus.SIGNED,
            can_reverse=principal.can(Permission.PAYMENTS_REVERSE),
            can_waive=principal.can(Permission.CHARGES_WAIVE) and live,
        )

    # ================= payments =================

    async def _today_or(self, value: date | None, field: str) -> date:
        today = cairo_today()
        day = value or today
        _not_future(day, today, field)
        return day

    async def record_payment(
        self, principal: Principal, contract_id: uuid.UUID, data: PaymentCreate
    ) -> Payment:
        await self.sales.visible_contract(principal, contract_id)
        contract, unit, lead = await lock_contract_chain(self.session, contract_id)
        if contract.status is ContractStatus.CANCELLATION_PENDING:
            raise Conflict(
                "A cancellation is waiting for a decision; no receipts until then",
                code=ErrorCode.CONTRACT_CANCELLATION_PENDING,
            )
        if contract.status is not ContractStatus.SIGNED:
            raise Conflict(
                "Payments are recorded on signed contracts", code=ErrorCode.CONTRACT_NOT_SIGNED,
                extra={"status": contract.status.value},
            )  # fmt: skip
        paid_on = await self._today_or(data.paid_on, "paid_on")
        await self.ledger.refresh(contract, unit, lead)  # penalties up to today first
        allocate_now = (
            data.method is not PaymentMethod.CHEQUE
            or await self.settings.get("cheque_allocate_on") == "received"
        )
        owed = await self.ledger.outstanding(contract.id)
        waiting = await self._pending_cheques(contract.id)
        if data.amount > owed - waiting:
            raise ValidationFailed(
                "This is more than the client owes on this contract",
                code=ErrorCode.PAYMENT_TOO_LARGE,
                extra={"field": "amount", "max": str(max(owed - waiting, ZERO))},
            )
        payment = Payment(
            receipt_number=await next_number(self.session, "P", utcnow()),
            kind=PaymentKind.RECEIPT,
            contact_id=contract.contact_id,
            contract_id=contract.id,
            reservation_id=None,
            amount=data.amount,
            paid_on=paid_on,
            method=data.method,
            bank_reference=data.bank_reference,
            cheque_number=data.cheque_number if data.method is PaymentMethod.CHEQUE else None,
            cheque_bank=data.cheque_bank if data.method is PaymentMethod.CHEQUE else None,
            cheque_due_date=data.cheque_due_date if data.method is PaymentMethod.CHEQUE else None,
            cheque_status=ChequeStatus.PENDING if data.method is PaymentMethod.CHEQUE else None,
            recorded_by_id=principal.id,
            notes=data.notes,
        )
        self.session.add(payment)
        await self.session.flush()
        if allocate_now:
            await self.ledger.allocate(payment, contract.id, paid_on)
        await self.ledger.refresh(contract, unit, lead)
        await about_contract(
            self.session, Kind.PAYMENT_RECEIVED, contract, actor_id=principal.id,
            receipt=payment.receipt_number, amount=payment.amount,
        )  # fmt: skip
        return payment

    async def _pending_cheques(self, contract_id: uuid.UUID) -> Decimal:
        """Cheques received but not allocated yet (they will be when they clear)."""
        allocated = (
            select(func.count())
            .where(PaymentAllocation.payment_id == Payment.id)
            .correlate(Payment)
            .scalar_subquery()
        )
        value = await self.session.scalar(
            select(func.coalesce(func.sum(Payment.amount), 0)).where(
                Payment.contract_id == contract_id,
                Payment.cheque_status == ChequeStatus.PENDING,
                allocated == 0,
            )
        )
        return Decimal(value or 0)

    async def _visible_payment(self, principal: Principal, payment_id: uuid.UUID) -> Payment:
        stmt = (
            select(Payment)
            .outerjoin(Contract, Contract.id == Payment.contract_id)
            .outerjoin(Reservation, Reservation.id == Payment.reservation_id)
            .join(Lead, Lead.id == func.coalesce(Contract.lead_id, Reservation.lead_id))
            .where(Payment.id == payment_id)
        )
        payment: Payment | None = await self.session.scalar(_scoped(stmt, principal))
        if payment is None:
            raise _not_found("Payment", ErrorCode.PAYMENT_NOT_FOUND)
        return payment

    async def _lock_payment(self, payment_id: uuid.UUID) -> Payment:
        return (
            await self.session.scalars(
                select(Payment)
                .where(Payment.id == payment_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).one()

    async def reverse_payment(
        self, principal: Principal, payment_id: uuid.UUID, data: PaymentReverse
    ) -> Payment:
        """Undo a payment recorded by mistake: a mirror entry dated today takes back what it
        paid for. The original stays in the ledger."""
        found = await self._visible_payment(principal, payment_id)
        chain = (
            await lock_contract_chain(self.session, found.contract_id)
            if found.contract_id is not None
            else None
        )
        payment = await self._lock_payment(payment_id)
        check_version(payment.version, data.version)
        if payment.kind is PaymentKind.REVERSAL or payment.cheque_status in (
            ChequeStatus.PENDING,
            ChequeStatus.BOUNCED,
        ):
            raise Conflict(
                "This entry can't be reversed", code=ErrorCode.PAYMENT_NOT_REVERSIBLE,
                extra={"reason": payment.cheque_status.value if payment.cheque_status
                       else "reversal"},
            )  # fmt: skip
        if await self.session.scalar(
            select(Payment.id).where(Payment.reversal_of_id == payment.id)
        ):
            raise Conflict(
                "This payment was already reversed", code=ErrorCode.PAYMENT_ALREADY_REVERSED
            )
        # A cancelled contract's receipts are settled by its refund, not taken back.
        if (
            chain is not None
            and chain[0].status is ContractStatus.CANCELLED
            and payment.cancellation_id is None
        ):
            raise Conflict(
                "The contract was cancelled; its money is settled through the refund",
                code=ErrorCode.PAYMENT_NOT_REVERSIBLE, extra={"reason": "contract_cancelled"},
            )  # fmt: skip
        today = cairo_today()
        reversal = Payment(
            receipt_number=await next_number(self.session, "P", utcnow()),
            kind=PaymentKind.REVERSAL,
            contact_id=payment.contact_id,
            contract_id=payment.contract_id,
            reservation_id=payment.reservation_id,
            amount=-payment.amount,
            paid_on=today,
            method=payment.method,
            bank_reference=payment.bank_reference,
            recorded_by_id=principal.id,
            reversal_of_id=payment.id,
            cancellation_id=payment.cancellation_id,
            notes=data.reason,
        )
        self.session.add(reversal)
        await self.session.flush()
        record(
            self.session, AuditAction.UPDATE, "payments", payment.id,
            before={"reversed": False}, after={"reversed": True, "reversal_id": str(reversal.id)},
            reason=data.reason,
        )  # fmt: skip
        if payment.cancellation_id is not None:  # a refund: what is owed back reopens
            cancellation = await lock_cancellation(self.session, payment.cancellation_id)
            await sync_refunded(self.session, cancellation)
        elif chain is not None:
            contract, unit, lead = chain
            await self.ledger.unallocate(payment, reversal, today)
            await self.ledger.refresh(contract, unit, lead)
        return reversal

    async def cheque_action(
        self, principal: Principal, payment_id: uuid.UUID, data: ChequeAction
    ) -> Payment:
        found = await self._visible_payment(principal, payment_id)
        chain = (
            await lock_contract_chain(self.session, found.contract_id)
            if found.contract_id is not None
            else None
        )
        payment = await self._lock_payment(payment_id)
        check_version(payment.version, data.version)
        if payment.cheque_status is not ChequeStatus.PENDING:
            raise Conflict(
                "This cheque was already cleared or bounced", code=ErrorCode.CHEQUE_NOT_PENDING,
                extra={"status": payment.cheque_status.value if payment.cheque_status else None},
            )  # fmt: skip
        on = await self._today_or(data.on, "on")
        if on < payment.paid_on:
            raise ValidationFailed(
                "A cheque can't clear before it was received", code=ErrorCode.VALIDATION_FAILED,
                extra={"field": "on"},
            )  # fmt: skip
        payment.cheque_settled_on = on
        if data.action == "clear":
            payment.cheque_status = ChequeStatus.CLEARED
            if chain is not None and await self.ledger.allocated_total(payment.id) == 0:
                await self.ledger.allocate(payment, chain[0].id, on)
        else:
            payment.cheque_status = ChequeStatus.BOUNCED
            if chain is not None:
                await self.ledger.unallocate(payment, payment, on)
        record(
            self.session, AuditAction.UPDATE, "payments", payment.id,
            before={"cheque_status": "pending"},
            after={"cheque_status": payment.cheque_status.value, "on": on.isoformat()},
            reason=data.reason,
        )  # fmt: skip
        await self.session.flush()
        if chain is not None:
            await self.ledger.refresh(*chain)
            if payment.cheque_status is ChequeStatus.BOUNCED:
                await about_contract(
                    self.session, Kind.CHEQUE_BOUNCED, chain[0], actor_id=principal.id,
                    cheque=payment.cheque_number, amount=payment.amount,
                )  # fmt: skip
        return payment

    async def refund_deposit(
        self, principal: Principal, reservation_id: uuid.UUID, data: RefundCreate
    ) -> Payment:
        """Give back (part of) the deposit of a reservation that ended without a contract.
        A signed contract's money is refunded through its cancellation (phase 8)."""
        reservation = await self.sales.visible_reservation(principal, reservation_id, lock=True)
        if reservation.status not in (ReservationStatus.CANCELLED, ReservationStatus.EXPIRED):
            raise Conflict(
                "Only the deposit of a cancelled or expired reservation can be refunded",
                code=ErrorCode.REFUND_NOT_ALLOWED, extra={"status": reservation.status.value},
            )  # fmt: skip
        paid_on = await self._today_or(data.paid_on, "paid_on")
        held = await self.session.scalar(
            select(func.coalesce(func.sum(Payment.amount), 0)).where(
                Payment.reservation_id == reservation.id,
                Payment.contract_id.is_(None),
            )
        )
        available = Decimal(held or 0)
        if data.amount > available:
            raise ValidationFailed(
                "This is more than the deposit still held", code=ErrorCode.REFUND_TOO_LARGE,
                extra={"field": "amount", "max": str(max(available, ZERO))},
            )  # fmt: skip
        refund = Payment(
            receipt_number=await next_number(self.session, "P", utcnow()),
            kind=PaymentKind.REFUND,
            contact_id=reservation.contact_id,
            reservation_id=reservation.id,
            amount=-data.amount,
            paid_on=paid_on,
            method=data.method,
            bank_reference=data.bank_reference,
            recorded_by_id=principal.id,
            notes=data.notes or data.reason,
        )
        self.session.add(refund)
        await self.session.flush()
        record(
            self.session, AuditAction.CREATE, "payments", refund.id,
            after={"kind": "refund", "amount": str(-data.amount),
                   "reservation_id": str(reservation.id)},
            reason=data.reason,
        )  # fmt: skip
        return refund

    def _payment_select(self) -> Select[Any]:
        recorder = aliased(User)
        agent = aliased(User)
        reversal = aliased(Payment)
        unit_id = func.coalesce(Contract.unit_id, Reservation.unit_id)
        return cast(
            Select[Any],
            select(
                Payment,
                Contact.full_name_ar,
                Contact.full_name_en,
                _phone(),
                Project.id,
                Project.name_ar,
                Project.name_en,
                Unit.code,
                Building.code,
                Lead.assigned_to_id,
                agent.full_name_ar,
                Contract.contract_number,
                Reservation.reservation_number,
                recorder.full_name_ar,
                reversal.id,
            )
            .outerjoin(Contract, Contract.id == Payment.contract_id)
            .outerjoin(Reservation, Reservation.id == Payment.reservation_id)
            .join(Lead, Lead.id == func.coalesce(Contract.lead_id, Reservation.lead_id))
            .join(Contact, Contact.id == Payment.contact_id)
            .join(Unit, Unit.id == unit_id)
            .join(Building, Building.id == Unit.building_id)
            .join(Project, Project.id == Unit.project_id)
            .outerjoin(agent, agent.id == Lead.assigned_to_id)
            .outerjoin(recorder, recorder.id == Payment.recorded_by_id)
            .outerjoin(
                reversal, and_(reversal.reversal_of_id == Payment.id, reversal.deleted_at.is_(None))
            ),
        )

    @staticmethod
    def _payment_row(row: Any, allocated: dict[uuid.UUID, Decimal]) -> PaymentOut:
        payment: Payment = row[0]
        (_, name_ar, name_en, phone, project_id, project_ar, project_en, unit, building,
         agent_id, agent_name, contract_no, reservation_no, recorder,
         reversal_id) = row  # fmt: skip
        return PaymentOut.model_validate(payment).model_copy(
            update={
                "contact_name_ar": name_ar,
                "contact_name_en": name_en,
                "contact_phone": phone,
                "project_id": project_id,
                "project_name_ar": project_ar,
                "project_name_en": project_en,
                "unit_code": unit,
                "building_code": building,
                "agent_id": agent_id,
                "agent_name": agent_name,
                "contract_number": contract_no,
                "reservation_number": reservation_no,
                "recorded_by_name": recorder,
                "reversed_by_id": reversal_id,
                "allocated": allocated.get(payment.id, ZERO),
            }
        )

    async def list_payments(
        self,
        principal: Principal,
        params: PageParams,
        sort: str | None,
        *,
        q: str | None = None,
        kind: builtins.list[PaymentKind] | None = None,
        method: builtins.list[PaymentMethod] | None = None,
        cheque_status: builtins.list[ChequeStatus] | None = None,
        project_id: uuid.UUID | None = None,
        contract_id: uuid.UUID | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
    ) -> Page[PaymentOut]:
        stmt = _scoped(self._payment_select(), principal)
        stmt = _search(stmt, q, Payment.receipt_number, Contract.contract_number,
                       Payment.cheque_number)  # fmt: skip
        if kind:
            stmt = stmt.where(Payment.kind.in_(kind))
        if method:
            stmt = stmt.where(Payment.method.in_(method))
        if cheque_status:
            stmt = stmt.where(Payment.cheque_status.in_(cheque_status))
        if project_id is not None:
            stmt = stmt.where(Project.id == project_id)
        if contract_id is not None:
            stmt = stmt.where(Payment.contract_id == contract_id)
        if date_from is not None:
            stmt = stmt.where(Payment.paid_on >= date_from)
        if date_to is not None:
            stmt = stmt.where(Payment.paid_on <= date_to)
        rows, total = await paginate_rows(self.session, stmt, params, PAYMENT_SORTER.parse(sort))
        allocated = await self._allocated_by_payment([r[0].id for r in rows])
        return make_page([self._payment_row(r, allocated) for r in rows], total, params)

    async def payment_detail(self, principal: Principal, payment_id: uuid.UUID) -> PaymentDetail:
        stmt = _scoped(self._payment_select(), principal).where(Payment.id == payment_id)
        row = (await self.session.execute(stmt.execution_options(populate_existing=True))).first()
        if row is None:
            raise _not_found("Payment", ErrorCode.PAYMENT_NOT_FOUND)
        allocated = await self._allocated_by_payment([payment_id])
        detail = PaymentDetail(**self._payment_row(row, allocated).model_dump())
        rows = await self.session.execute(
            select(PaymentAllocation, Installment.seq, ContractCharge.kind)
            .outerjoin(Installment, Installment.id == PaymentAllocation.installment_id)
            .outerjoin(ContractCharge, ContractCharge.id == PaymentAllocation.charge_id)
            .where(PaymentAllocation.payment_id == payment_id)
            .order_by(PaymentAllocation.created_at, Installment.seq)
        )
        detail.allocations = [
            AllocationOut(installment_id=a.installment_id, installment_seq=seq,
                          charge_id=a.charge_id, charge_kind=kind, amount=a.amount,
                          allocated_on=a.allocated_on)
            for a, seq, kind in rows
        ]  # fmt: skip
        return detail

    # ================= charges =================

    async def add_charge(
        self, principal: Principal, contract_id: uuid.UUID, data: ChargeCreate
    ) -> ContractCharge:
        contract = await self.sales.visible_contract(principal, contract_id, lock=True)
        if contract.status not in LIVE_CONTRACT:
            raise Conflict(
                "Charges are added to signed contracts", code=ErrorCode.CONTRACT_NOT_SIGNED,
                extra={"status": contract.status.value},
            )  # fmt: skip
        charge = ContractCharge(
            contract_id=contract.id,
            kind=data.kind,
            description=data.description,
            due_date=data.due_date,
            amount=data.amount,
        )
        self.session.add(charge)
        await self.session.flush()
        record(
            self.session, AuditAction.CREATE, "contract_charges", charge.id,
            after={"contract_id": str(contract.id), "kind": data.kind.value,
                   "amount": str(data.amount), "due_date": data.due_date.isoformat()},
            reason=data.description,
        )  # fmt: skip
        return charge

    async def waive_charge(
        self, principal: Principal, charge_id: uuid.UUID, data: ChargeWaive
    ) -> ContractCharge:
        """Forgive what is owed on a charge (Finance, with a reason). A penalty keeps
        accruing afterwards while its installment stays unpaid: the waiver covers what had
        accrued, and later recomputations never take it back."""
        found = await self.session.get(ContractCharge, charge_id)
        if found is None or found.deleted_at is not None:
            raise _not_found("Charge", ErrorCode.CHARGE_NOT_FOUND)
        await self.sales.visible_contract(principal, found.contract_id, lock=True)
        charge = (
            await self.session.scalars(
                select(ContractCharge)
                .where(ContractCharge.id == charge_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).one()
        check_version(charge.version, data.version)
        if charge.status is not ChargeStatus.OPEN or charge.outstanding <= 0:
            raise Conflict(
                "Nothing is owed on this charge", code=ErrorCode.CHARGE_NOT_OPEN,
                extra={"status": charge.status.value},
            )  # fmt: skip
        amount = data.amount if data.amount is not None else charge.outstanding
        if amount > charge.outstanding:
            raise ValidationFailed(
                "This is more than is owed on the charge", code=ErrorCode.WAIVE_TOO_LARGE,
                extra={"field": "amount", "max": str(charge.outstanding)},
            )  # fmt: skip
        before = charge.waived_amount
        charge.waived_amount += amount
        charge.waived_by_id = principal.id
        charge.waived_at = utcnow()
        charge.waive_reason = data.reason
        charge.status = charge_status(charge)
        await self.session.flush()
        record(
            self.session, AuditAction.UPDATE, "contract_charges", charge.id,
            before={"waived_amount": str(before)},
            after={"waived_amount": str(charge.waived_amount), "waived": str(amount)},
            reason=data.reason,
        )  # fmt: skip
        return charge

    # ================= collections =================

    def _collection_select(self) -> Select[Any]:
        penalty = (
            select(
                func.coalesce(
                    func.sum(
                        ContractCharge.amount
                        - ContractCharge.paid_amount
                        - ContractCharge.waived_amount
                    ),
                    0,
                )
            )
            .where(
                ContractCharge.installment_id == Installment.id,
                ContractCharge.kind == ChargeKind.LATE_PENALTY,
                ContractCharge.status == ChargeStatus.OPEN,
                ContractCharge.deleted_at.is_(None),
            )
            .correlate(Installment)
            .scalar_subquery()
        )
        agent = aliased(User)
        return cast(
            Select[Any],
            select(
                Installment,
                Contact.full_name_ar,
                Contact.full_name_en,
                _phone(),
                Project.id,
                Project.name_ar,
                Project.name_en,
                Unit.code,
                Building.code,
                Lead.assigned_to_id,
                agent.full_name_ar,
                Contract.contract_number,
                penalty,
            )
            .join(Contract, Contract.id == Installment.contract_id)
            .join(Lead, Lead.id == Contract.lead_id)
            .join(Contact, Contact.id == Contract.contact_id)
            .join(Unit, Unit.id == Contract.unit_id)
            .join(Building, Building.id == Unit.building_id)
            .join(Project, Project.id == Unit.project_id)
            .outerjoin(agent, agent.id == Lead.assigned_to_id)
            .where(
                Contract.status.in_(LIVE_CONTRACT),
                Installment.status.in_(
                    [InstallmentStatus.PENDING, InstallmentStatus.PARTIALLY_PAID,
                     InstallmentStatus.OVERDUE]
                ),
            ),
        )  # fmt: skip

    async def list_collections(
        self,
        principal: Principal,
        params: PageParams,
        sort: str | None,
        *,
        q: str | None = None,
        status: builtins.list[InstallmentStatus] | None = None,
        project_id: uuid.UUID | None = None,
        due_from: date | None = None,
        due_to: date | None = None,
        kind: builtins.list[InstallmentKind] | None = None,
    ) -> Page[CollectionRow]:
        stmt = _scoped(self._collection_select(), principal)
        stmt = _search(stmt, q, Contract.contract_number)
        if status:
            stmt = stmt.where(Installment.status.in_(status))
        if project_id is not None:
            stmt = stmt.where(Project.id == project_id)
        if due_from is not None:
            stmt = stmt.where(Installment.due_date >= due_from)
        if due_to is not None:
            stmt = stmt.where(Installment.due_date <= due_to)
        if kind:
            stmt = stmt.where(Installment.kind.in_(kind))
        rows, total = await paginate_rows(self.session, stmt, params, COLLECTION_SORTER.parse(sort))
        today = cairo_today()
        items = []
        for row in rows:
            inst: Installment = row[0]
            (_, name_ar, name_en, phone, project_id_, project_ar, project_en, unit, building,
             agent_id, agent_name, contract_no, penalty) = row  # fmt: skip
            items.append(
                CollectionRow(
                    **InstallmentOut.model_validate(inst).model_dump(),
                    contact_name_ar=name_ar, contact_name_en=name_en, contact_phone=phone,
                    project_id=project_id_, project_name_ar=project_ar,
                    project_name_en=project_en, unit_code=unit, building_code=building,
                    agent_id=agent_id, agent_name=agent_name, contract_number=contract_no,
                    days_overdue=max((today - inst.due_date).days, 0)
                    if inst.status is InstallmentStatus.OVERDUE else 0,
                ).model_copy(update={"penalty_outstanding": Decimal(penalty or 0)})
            )  # fmt: skip
        return make_page(items, total, params)

    async def collections_summary(
        self, principal: Principal, project_id: uuid.UUID | None = None
    ) -> CollectionsSummary:
        today = cairo_today()
        base = (
            select(Installment)
            .join(Contract, Contract.id == Installment.contract_id)
            .join(Lead, Lead.id == Contract.lead_id)
            .where(Contract.status.in_(LIVE_CONTRACT))
        )
        if project_id is not None:
            base = base.where(Contract.project_id == project_id)
        base = _scoped(base, principal)
        outstanding = Installment.amount - Installment.paid_amount
        overdue = await self.session.execute(
            base.with_only_columns(func.count(), func.coalesce(func.sum(outstanding), 0)).where(
                Installment.status == InstallmentStatus.OVERDUE
            )
        )
        overdue_count, overdue_amount = overdue.one()
        upcoming = await self.session.scalar(
            base.with_only_columns(func.coalesce(func.sum(outstanding), 0)).where(
                Installment.status.in_(
                    [InstallmentStatus.PENDING, InstallmentStatus.PARTIALLY_PAID]
                ),
                Installment.due_date.between(today, today + timedelta(days=30)),
            )
        )
        charges = (
            select(
                func.coalesce(
                    func.sum(
                        ContractCharge.amount
                        - ContractCharge.paid_amount
                        - ContractCharge.waived_amount
                    ),
                    0,
                )
            )
            .join(Contract, Contract.id == ContractCharge.contract_id)
            .join(Lead, Lead.id == Contract.lead_id)
            .where(
                ContractCharge.kind == ChargeKind.LATE_PENALTY,
                ContractCharge.status == ChargeStatus.OPEN,
                Contract.status.in_(LIVE_CONTRACT),
            )
        )
        if project_id is not None:
            charges = charges.where(Contract.project_id == project_id)
        penalties = await self.session.scalar(_scoped(charges, principal))
        money = (
            select(Payment)
            .outerjoin(Contract, Contract.id == Payment.contract_id)
            .outerjoin(Reservation, Reservation.id == Payment.reservation_id)
            .join(Lead, Lead.id == func.coalesce(Contract.lead_id, Reservation.lead_id))
        )
        if project_id is not None:
            money = money.join(
                Unit, Unit.id == func.coalesce(Contract.unit_id, Reservation.unit_id)
            ).where(Unit.project_id == project_id)
        money = _scoped(money, principal)
        cheques = await self.session.execute(
            money.with_only_columns(func.count(), func.coalesce(func.sum(Payment.amount), 0)).where(
                Payment.cheque_status == ChequeStatus.PENDING
            )
        )
        cheque_count, cheque_amount = cheques.one()
        month_start = today.replace(day=1)
        collected = await self.session.scalar(
            money.with_only_columns(func.coalesce(func.sum(Payment.amount), 0)).where(
                Payment.paid_on >= month_start,
                or_(Payment.cheque_status.is_(None), Payment.cheque_status == ChequeStatus.CLEARED),
            )
        )
        return CollectionsSummary(
            overdue_count=int(overdue_count),
            overdue_amount=Decimal(overdue_amount),
            due_next_30_days=Decimal(upcoming or 0),
            penalties_outstanding=Decimal(penalties or 0),
            pending_cheques_count=int(cheque_count),
            pending_cheques_amount=Decimal(cheque_amount),
            collected_this_month=Decimal(collected or 0),
        )
