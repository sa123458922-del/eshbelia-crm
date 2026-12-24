"""Broker companies and agents, commission rules and commissions (Phase 7).

- a company's Arabic name and commercial register number are unique; an agent's phone is
  unique among agents (it is how a broker is recognised on the phone)
- a company or agent that has leads or commissions can be suspended or deactivated, not
  deleted (``IN_USE``)
- commission rules for the same project, company and unit type can't overlap in time
  (``COMMISSION_RULE_OVERLAP``); the scope of a rule is fixed once made
- commissions follow the contract's data scope; their status moves pending → eligible by
  itself (:mod:`app.modules.brokers.commissions`), then approved → paid by Finance, or
  cancelled with a reason. The rate can be set by hand, with a reason, before approval.
"""

from __future__ import annotations

import builtins
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import Select, and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.deps import Principal
from app.core.arabic import ar_normalize, like_pattern
from app.core.clock import cairo_today, utcnow
from app.core.editing import check_version, soft_delete, updated_fields
from app.core.errors import Conflict, ErrorCode, NotFound, ValidationFailed
from app.core.pagination import Page, PageParams, Sorter, make_page, paginate_rows
from app.core.phone import InvalidPhone, normalize_phone
from app.db.audit import record
from app.modules.audit.models import AuditAction
from app.modules.brokers.commissions import base_for, commission_amount
from app.modules.brokers.models import (
    BrokerAgent,
    BrokerCompany,
    BrokerStatus,
    Commission,
    CommissionRule,
    CommissionStatus,
)
from app.modules.brokers.schemas import (
    AgentCreate,
    AgentLogin,
    AgentOption,
    AgentOut,
    AgentUpdate,
    CommissionAdjust,
    CommissionApprove,
    CommissionCancel,
    CommissionClawback,
    CommissionOut,
    CommissionPay,
    CommissionTotals,
    CompanyCreate,
    CompanyDetail,
    CompanyOption,
    CompanyOut,
    CompanyStats,
    CompanyUpdate,
    RuleCreate,
    RuleOut,
    RuleUpdate,
)
from app.modules.contacts.models import Contact
from app.modules.finance.models import Installment, InstallmentKind, InstallmentStatus
from app.modules.inventory.models import Project, Unit
from app.modules.leads.models import CLOSED_STAGES, Lead
from app.modules.leads.scope import lead_clause
from app.modules.notifications.catalog import EntityType, Kind
from app.modules.notifications.events import about_contract
from app.modules.sales.models import Contract, ContractStatus
from app.modules.users.models import User

ZERO = Decimal(0)

COMPANY_SORTER = Sorter(
    {
        "name": BrokerCompany.name_ar,
        "created_at": BrokerCompany.created_at,
        "agreement_end": BrokerCompany.agreement_end,
    },
    default="name",
    tiebreaker=BrokerCompany.id,
)
RULE_SORTER = Sorter(
    {
        "effective_from": CommissionRule.effective_from,
        "rate_pct": CommissionRule.rate_pct,
        "created_at": CommissionRule.created_at,
    },
    default="-effective_from",
    tiebreaker=CommissionRule.id,
)
COMMISSION_SORTER = Sorter(
    {
        "created_at": Commission.created_at,
        "amount": Commission.amount,
        "eligible_at": Commission.eligible_at,
        "paid_on": Commission.paid_on,
        "contract_date": Contract.contract_date,
    },
    default="-created_at",
    tiebreaker=Commission.id,
)
# Commissions Finance still owes the broker.
DUE_STATUSES = (CommissionStatus.ELIGIBLE, CommissionStatus.APPROVED)
PAID_STATUSES = (CommissionStatus.PAID,)


def _company_not_found() -> NotFound:
    return NotFound("Broker company not found", code=ErrorCode.BROKER_COMPANY_NOT_FOUND)


def _agent_not_found() -> NotFound:
    return NotFound("Broker agent not found", code=ErrorCode.BROKER_AGENT_NOT_FOUND)


def _phone(raw: str | None, field: str) -> str | None:
    if raw is None:
        return None
    try:
        return normalize_phone(raw)
    except InvalidPhone as exc:  # pragma: no cover - the schema validated it already
        raise ValidationFailed(
            "Invalid phone number", code=ErrorCode.PHONE_INVALID, extra={"field": field}
        ) from exc


def _status_invalid(commission: Commission, wanted: str) -> Conflict:
    return Conflict(
        f"This commission is {commission.status.value}; it can't be {wanted}",
        code=ErrorCode.COMMISSION_STATUS_INVALID,
        extra={"status": commission.status.value},
    )


def collected_pct_expr() -> Any:
    """Share of the contract's net price paid towards installments (maintenance excluded),
    as a correlated scalar subquery on ``Contract``."""
    paid = (
        select(func.coalesce(func.sum(Installment.paid_amount), 0))
        .where(
            Installment.contract_id == Contract.id,
            Installment.kind != InstallmentKind.MAINTENANCE,
            Installment.status != InstallmentStatus.CANCELLED,
            Installment.deleted_at.is_(None),
        )
        .correlate(Contract)
        .scalar_subquery()
    )
    return func.round(paid * 100 / func.nullif(Contract.net_price, 0), 4)


class BrokerService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ================= companies =================

    async def company(self, company_id: uuid.UUID, *, lock: bool = False) -> BrokerCompany:
        stmt = select(BrokerCompany).where(BrokerCompany.id == company_id)
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        found: BrokerCompany | None = await self.session.scalar(stmt)
        if found is None:
            raise _company_not_found()
        return found

    async def stats(self, company_ids: builtins.list[uuid.UUID]) -> dict[uuid.UUID, CompanyStats]:
        out = {cid: CompanyStats() for cid in company_ids}
        if not company_ids:
            return out
        agents = await self.session.execute(
            select(
                BrokerAgent.broker_company_id,
                func.count(),
                func.count().filter(BrokerAgent.is_active.is_(True)),
            )
            .where(BrokerAgent.broker_company_id.in_(company_ids))
            .group_by(BrokerAgent.broker_company_id)
        )
        for cid, total, active in agents.all():
            out[cid].agents, out[cid].active_agents = total, active
        leads = await self.session.execute(
            select(
                Lead.broker_company_id,
                func.count(),
                func.count().filter(Lead.stage.not_in(CLOSED_STAGES)),
            )
            .where(Lead.broker_company_id.in_(company_ids))
            .group_by(Lead.broker_company_id)
        )
        for lead_cid, total, open_ in leads.all():
            if lead_cid is not None:
                out[lead_cid].leads, out[lead_cid].open_leads = total, open_
        contracts = await self.session.execute(
            select(Lead.broker_company_id, func.count(Contract.id))
            .join(Contract, Contract.lead_id == Lead.id)
            .where(
                Lead.broker_company_id.in_(company_ids),
                Contract.status.in_((ContractStatus.SIGNED, ContractStatus.CANCELLATION_PENDING)),
            )
            .group_by(Lead.broker_company_id)
        )
        for contract_cid, total in contracts.all():
            if contract_cid is not None:
                out[contract_cid].contracts = total
        money = await self.session.execute(
            select(
                Commission.broker_company_id,
                func.coalesce(
                    func.sum(Commission.amount).filter(Commission.status.in_(DUE_STATUSES)), 0
                ),
                func.coalesce(
                    func.sum(Commission.amount).filter(Commission.status.in_(PAID_STATUSES)), 0
                ),
            )
            .where(Commission.broker_company_id.in_(company_ids))
            .group_by(Commission.broker_company_id)
        )
        for cid, due, paid in money.all():
            out[cid].commissions_due, out[cid].commissions_paid = due, paid
        return out

    async def _company_out(self, company: BrokerCompany) -> CompanyOut:
        stats = (await self.stats([company.id]))[company.id]
        return CompanyOut.model_validate(company).model_copy(update={"stats": stats})

    async def list_companies(
        self,
        params: PageParams,
        sort: str | None,
        *,
        q: str | None = None,
        status: BrokerStatus | None = None,
    ) -> Page[CompanyOut]:
        stmt: Select[Any] = select(BrokerCompany)
        if status is not None:
            stmt = stmt.where(BrokerCompany.status == status)
        if q and q.strip():
            pattern = like_pattern(q.strip())
            agent_match = (
                select(BrokerAgent.id)
                .where(
                    BrokerAgent.broker_company_id == BrokerCompany.id,
                    or_(
                        BrokerAgent.full_name_ar.ilike(pattern, "\\"),
                        BrokerAgent.full_name_en.ilike(pattern, "\\"),
                        BrokerAgent.phone_e164.ilike(pattern, "\\"),
                    ),
                )
                .exists()
            )
            stmt = stmt.where(
                or_(
                    BrokerCompany.name_ar.ilike(pattern, "\\"),
                    BrokerCompany.name_en.ilike(pattern, "\\"),
                    BrokerCompany.commercial_register_no.ilike(pattern, "\\"),
                    BrokerCompany.phone_e164.ilike(pattern, "\\"),
                    agent_match,
                )
            )
        rows, total = await paginate_rows(self.session, stmt, params, COMPANY_SORTER.parse(sort))
        companies = [r[0] for r in rows]
        stats = await self.stats([c.id for c in companies])
        items = [
            CompanyOut.model_validate(c).model_copy(update={"stats": stats[c.id]})
            for c in companies
        ]
        return make_page(items, total, params)

    async def company_detail(self, company_id: uuid.UUID) -> CompanyDetail:
        company = await self.company(company_id)
        out = await self._company_out(company)
        agents = (
            await self.session.scalars(
                select(BrokerAgent)
                .where(BrokerAgent.broker_company_id == company_id)
                .order_by(BrokerAgent.is_active.desc(), BrokerAgent.full_name_ar)
            )
        ).all()
        return CompanyDetail(**out.model_dump(), agents=await self._agents_out(list(agents)))

    async def options(self) -> builtins.list[CompanyOption]:
        companies = (
            await self.session.scalars(
                select(BrokerCompany)
                .where(BrokerCompany.status == BrokerStatus.ACTIVE)
                .order_by(BrokerCompany.name_ar)
            )
        ).all()
        agents = (
            await self.session.scalars(
                select(BrokerAgent)
                .where(
                    BrokerAgent.broker_company_id.in_([c.id for c in companies]),
                    BrokerAgent.is_active.is_(True),
                )
                .order_by(BrokerAgent.full_name_ar)
            )
        ).all()
        by_company: dict[uuid.UUID, builtins.list[AgentOption]] = {}
        for agent in agents:
            by_company.setdefault(agent.broker_company_id, []).append(
                AgentOption.model_validate(agent, from_attributes=True)
            )
        return [
            CompanyOption(
                id=c.id,
                name_ar=c.name_ar,
                name_en=c.name_en,
                status=c.status,
                agents=by_company.get(c.id, []),
            )
            for c in companies
        ]

    async def _ensure_company_unique(
        self, name_ar: str | None, register_no: str | None, exclude: uuid.UUID | None = None
    ) -> None:
        if name_ar is not None:
            stmt = select(BrokerCompany.id).where(
                func.lower(BrokerCompany.name_ar) == name_ar.lower()
            )
            if exclude is not None:
                stmt = stmt.where(BrokerCompany.id != exclude)
            if await self.session.scalar(stmt.limit(1)) is not None:
                raise Conflict(
                    "A broker company with this name already exists",
                    code=ErrorCode.BROKER_NAME_TAKEN,
                    extra={"field": "name_ar"},
                )
        if register_no is not None:
            stmt = select(BrokerCompany.id).where(
                BrokerCompany.commercial_register_no == register_no
            )
            if exclude is not None:
                stmt = stmt.where(BrokerCompany.id != exclude)
            if await self.session.scalar(stmt.limit(1)) is not None:
                raise Conflict(
                    "Another broker company has this commercial register number",
                    code=ErrorCode.BROKER_REGISTER_TAKEN,
                    extra={"field": "commercial_register_no"},
                )

    async def create_company(self, data: CompanyCreate) -> BrokerCompany:
        await self._ensure_company_unique(data.name_ar, data.commercial_register_no)
        company = BrokerCompany(
            **data.model_dump(exclude={"phone"}), phone_e164=_phone(data.phone, "phone")
        )
        self.session.add(company)
        await self.session.flush()
        return company

    async def update_company(self, company_id: uuid.UUID, data: CompanyUpdate) -> BrokerCompany:
        company = await self.company(company_id, lock=True)
        check_version(company.version, data.version)
        fields = updated_fields(data, required=("name_ar", "status"))
        await self._ensure_company_unique(
            data.name_ar if "name_ar" in fields else None,
            data.commercial_register_no if "commercial_register_no" in fields else None,
            exclude=company.id,
        )
        for name in fields:
            if name == "phone":
                company.phone_e164 = _phone(data.phone, "phone")
            else:
                setattr(company, name, getattr(data, name))
        if (
            company.agreement_start is not None
            and company.agreement_end is not None
            and company.agreement_end < company.agreement_start
        ):
            raise ValidationFailed(
                "The agreement ends before it starts", extra={"field": "agreement_end"}
            )
        await self.session.flush()
        return company

    async def delete_company(self, company_id: uuid.UUID, version: int, actor: uuid.UUID) -> None:
        """Only a company nothing points at: otherwise suspend it."""
        company = await self.company(company_id, lock=True)
        check_version(company.version, version)
        used = await self.session.scalar(
            select(Lead.id).where(Lead.broker_company_id == company_id).limit(1)
        ) or await self.session.scalar(
            select(Commission.id).where(Commission.broker_company_id == company_id).limit(1)
        )
        login = await self.session.scalar(
            select(User.id)
            .join(BrokerAgent, BrokerAgent.id == User.broker_agent_id)
            .where(BrokerAgent.broker_company_id == company_id)
            .limit(1)
        )
        if used is not None or login is not None:
            raise Conflict(
                "This company has clients, commissions or portal logins: suspend it instead",
                code=ErrorCode.IN_USE,
            )
        for agent in (
            await self.session.scalars(
                select(BrokerAgent).where(BrokerAgent.broker_company_id == company_id)
            )
        ).all():
            soft_delete(agent, actor)
        soft_delete(company, actor)
        await self.session.flush()

    # ================= agents =================

    async def agent(self, agent_id: uuid.UUID, *, lock: bool = False) -> BrokerAgent:
        stmt = select(BrokerAgent).where(BrokerAgent.id == agent_id)
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        found: BrokerAgent | None = await self.session.scalar(stmt)
        if found is None:
            raise _agent_not_found()
        return found

    async def _agents_out(self, agents: builtins.list[BrokerAgent]) -> builtins.list[AgentOut]:
        ids = [a.id for a in agents]
        if not ids:
            return []
        logins = {
            u.broker_agent_id: u
            for u in (
                await self.session.scalars(select(User).where(User.broker_agent_id.in_(ids)))
            ).all()
        }
        lead_rows = await self.session.execute(
            select(Lead.broker_agent_id, func.count())
            .where(Lead.broker_agent_id.in_(ids))
            .group_by(Lead.broker_agent_id)
        )
        leads: dict[Any, int] = {row[0]: row[1] for row in lead_rows.all()}
        out = []
        for agent in agents:
            user = logins.get(agent.id)
            out.append(
                AgentOut.model_validate(agent).model_copy(
                    update={
                        "leads": leads.get(agent.id, 0),
                        "login": AgentLogin(
                            user_id=user.id,
                            email=user.email,
                            is_active=user.is_active,
                            last_login_at=user.last_login_at,
                        )
                        if user
                        else None,
                    }
                )
            )
        return out

    async def agent_out(self, agent: BrokerAgent) -> AgentOut:
        return (await self._agents_out([agent]))[0]

    async def _ensure_agent_phone_free(self, phone: str, exclude: uuid.UUID | None = None) -> None:
        stmt = select(BrokerAgent.id).where(BrokerAgent.phone_e164 == phone)
        if exclude is not None:
            stmt = stmt.where(BrokerAgent.id != exclude)
        if await self.session.scalar(stmt.limit(1)) is not None:
            raise Conflict(
                "Another broker agent has this phone number",
                code=ErrorCode.BROKER_PHONE_TAKEN,
                extra={"field": "phone"},
            )

    async def add_agent(self, company_id: uuid.UUID, data: AgentCreate) -> BrokerAgent:
        await self.company(company_id)
        phone = _phone(data.phone, "phone")
        assert phone is not None
        await self._ensure_agent_phone_free(phone)
        agent = BrokerAgent(
            broker_company_id=company_id,
            full_name_ar=data.full_name_ar,
            full_name_en=data.full_name_en,
            phone_e164=phone,
            email=data.email,
            is_active=data.is_active,
        )
        self.session.add(agent)
        await self.session.flush()
        return agent

    async def update_agent(self, agent_id: uuid.UUID, data: AgentUpdate) -> BrokerAgent:
        agent = await self.agent(agent_id, lock=True)
        check_version(agent.version, data.version)
        fields = updated_fields(data, required=("full_name_ar", "phone", "is_active"))
        for name in fields:
            if name == "phone":
                phone = _phone(data.phone, "phone")
                assert phone is not None
                await self._ensure_agent_phone_free(phone, exclude=agent.id)
                agent.phone_e164 = phone
            else:
                setattr(agent, name, getattr(data, name))
        await self.session.flush()
        return agent

    async def delete_agent(self, agent_id: uuid.UUID, version: int, actor: uuid.UUID) -> None:
        agent = await self.agent(agent_id, lock=True)
        check_version(agent.version, version)
        used = (
            await self.session.scalar(
                select(Lead.id).where(Lead.broker_agent_id == agent_id).limit(1)
            )
            or await self.session.scalar(
                select(Commission.id).where(Commission.broker_agent_id == agent_id).limit(1)
            )
            or await self.session.scalar(
                select(User.id).where(User.broker_agent_id == agent_id).limit(1)
            )
        )
        if used is not None:
            raise Conflict(
                "This agent has clients, commissions or a portal login: deactivate them instead",
                code=ErrorCode.IN_USE,
            )
        soft_delete(agent, actor)
        await self.session.flush()

    async def attribution(
        self, company_id: uuid.UUID | None, agent_id: uuid.UUID | None
    ) -> tuple[BrokerCompany | None, BrokerAgent | None]:
        """Check a broker credit given on a lead: an active company, and an active agent of
        that company."""
        if company_id is None:
            if agent_id is not None:
                raise ValidationFailed(
                    "Choose the broker company too", extra={"field": "broker_company_id"}
                )
            return None, None
        company = await self.session.scalar(
            select(BrokerCompany).where(BrokerCompany.id == company_id)
        )
        if company is None:
            raise ValidationFailed(
                "Broker company not found",
                code=ErrorCode.BROKER_COMPANY_NOT_FOUND,
                extra={"field": "broker_company_id"},
            )
        if company.status is not BrokerStatus.ACTIVE:
            raise ValidationFailed(
                "This broker company is suspended",
                code=ErrorCode.BROKER_SUSPENDED,
                extra={"field": "broker_company_id"},
            )
        if agent_id is None:
            return company, None
        agent = await self.session.scalar(
            select(BrokerAgent).where(
                BrokerAgent.id == agent_id, BrokerAgent.broker_company_id == company_id
            )
        )
        if agent is None:
            raise ValidationFailed(
                "This agent doesn't work for that broker company",
                code=ErrorCode.BROKER_AGENT_NOT_FOUND,
                extra={"field": "broker_agent_id"},
            )
        if not agent.is_active:
            raise ValidationFailed(
                "This broker agent is inactive",
                code=ErrorCode.BROKER_AGENT_INACTIVE,
                extra={"field": "broker_agent_id"},
            )
        return company, agent


class RuleService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _select(self) -> Select[Any]:
        used = (
            select(func.count(Commission.id))
            .where(Commission.commission_rule_id == CommissionRule.id)
            .correlate(CommissionRule)
            .scalar_subquery()
        )
        return cast(
            Select[Any],
            select(
                CommissionRule,
                Project.name_ar,
                Project.name_en,
                BrokerCompany.name_ar,
                BrokerCompany.name_en,
                used,
            )
            .outerjoin(Project, Project.id == CommissionRule.project_id)
            .outerjoin(BrokerCompany, BrokerCompany.id == CommissionRule.broker_company_id),
        )

    @staticmethod
    def _out(row: Any, today: date) -> RuleOut:
        rule, p_ar, p_en, c_ar, c_en, used = row
        in_effect = rule.effective_from <= today and (
            rule.effective_to is None or rule.effective_to >= today
        )
        return RuleOut.model_validate(rule).model_copy(
            update={
                "project_name_ar": p_ar,
                "project_name_en": p_en,
                "company_name_ar": c_ar,
                "company_name_en": c_en,
                "commissions": used or 0,
                "in_effect": in_effect,
            }
        )

    async def list(
        self,
        params: PageParams,
        sort: str | None,
        *,
        project_id: uuid.UUID | None = None,
        broker_company_id: uuid.UUID | None = None,
        in_effect: bool | None = None,
    ) -> Page[RuleOut]:
        stmt = self._select()
        today = cairo_today()
        if project_id is not None:
            stmt = stmt.where(CommissionRule.project_id == project_id)
        if broker_company_id is not None:
            stmt = stmt.where(CommissionRule.broker_company_id == broker_company_id)
        if in_effect is not None:
            current = and_(
                CommissionRule.effective_from <= today,
                or_(CommissionRule.effective_to.is_(None), CommissionRule.effective_to >= today),
            )
            stmt = stmt.where(current if in_effect else ~current)
        rows, total = await paginate_rows(self.session, stmt, params, RULE_SORTER.parse(sort))
        return make_page([self._out(r, today) for r in rows], total, params)

    async def rule(self, rule_id: uuid.UUID, *, lock: bool = False) -> CommissionRule:
        stmt = select(CommissionRule).where(CommissionRule.id == rule_id)
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        found: CommissionRule | None = await self.session.scalar(stmt)
        if found is None:
            raise NotFound("Commission rule not found", code=ErrorCode.COMMISSION_RULE_NOT_FOUND)
        return found

    async def detail(self, rule_id: uuid.UUID) -> RuleOut:
        row = (
            await self.session.execute(self._select().where(CommissionRule.id == rule_id))
        ).first()
        if row is None:
            raise NotFound("Commission rule not found", code=ErrorCode.COMMISSION_RULE_NOT_FOUND)
        return self._out(row, cairo_today())

    async def _ensure_no_overlap(self, rule: CommissionRule) -> None:
        # One writer at a time: rules change rarely and the check spans rows.
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext('commission_rules'))")
        )
        far = date(9999, 12, 31)
        stmt = select(CommissionRule.id).where(
            CommissionRule.project_id.is_not_distinct_from(rule.project_id),
            CommissionRule.broker_company_id.is_not_distinct_from(rule.broker_company_id),
            CommissionRule.unit_type.is_not_distinct_from(rule.unit_type),
            CommissionRule.effective_from <= (rule.effective_to or far),
            func.coalesce(CommissionRule.effective_to, far) >= rule.effective_from,
        )
        if rule.id is not None:
            stmt = stmt.where(CommissionRule.id != rule.id)
        clash = await self.session.scalar(stmt.limit(1))
        if clash is not None:
            raise Conflict(
                "Another rule for the same project, broker and unit type covers these dates",
                code=ErrorCode.COMMISSION_RULE_OVERLAP,
                extra={"rule_id": str(clash), "field": "effective_from"},
            )

    async def create(self, data: RuleCreate) -> CommissionRule:
        if data.project_id is not None and await self.session.get(Project, data.project_id) is None:
            raise ValidationFailed(
                "Project not found",
                code=ErrorCode.PROJECT_NOT_FOUND,
                extra={"field": "project_id"},
            )
        if data.broker_company_id is not None:
            company = await self.session.scalar(
                select(BrokerCompany.id).where(BrokerCompany.id == data.broker_company_id)
            )
            if company is None:
                raise ValidationFailed(
                    "Broker company not found",
                    code=ErrorCode.BROKER_COMPANY_NOT_FOUND,
                    extra={"field": "broker_company_id"},
                )
        rule = CommissionRule(**data.model_dump())
        await self._ensure_no_overlap(rule)
        self.session.add(rule)
        await self.session.flush()
        return rule

    async def update(self, rule_id: uuid.UUID, data: RuleUpdate) -> CommissionRule:
        rule = await self.rule(rule_id, lock=True)
        check_version(rule.version, data.version)
        fields = updated_fields(
            data, required=("rate_pct", "basis", "eligible_after_collected_pct", "effective_from")
        )
        for name in fields:
            setattr(rule, name, getattr(data, name))
        if rule.effective_to is not None and rule.effective_to < rule.effective_from:
            raise ValidationFailed(
                "The rule ends before it starts", extra={"field": "effective_to"}
            )
        await self._ensure_no_overlap(rule)
        await self.session.flush()
        return rule

    async def delete(self, rule_id: uuid.UUID, version: int, actor: uuid.UUID) -> None:
        """Commissions keep their own copy of the rate, so a used rule can go too."""
        rule = await self.rule(rule_id, lock=True)
        check_version(rule.version, version)
        soft_delete(rule, actor)
        await self.session.flush()


class CommissionService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _select(self) -> Select[Any]:
        agent = aliased(BrokerAgent)
        approver = aliased(User)
        return cast(
            Select[Any],
            select(
                Commission,
                Contract.contract_number,
                Contract.status,
                Contract.contract_date,
                Contract.project_id,
                Project.name_ar,
                Project.name_en,
                Unit.code,
                Contact.full_name_ar,
                Contact.full_name_en,
                BrokerCompany.name_ar,
                BrokerCompany.name_en,
                agent.full_name_ar,
                agent.full_name_en,
                approver.full_name_ar,
                collected_pct_expr(),
            )
            .join(Contract, Contract.id == Commission.contract_id)
            .join(Lead, Lead.id == Contract.lead_id)
            .join(Project, Project.id == Contract.project_id)
            .join(Unit, Unit.id == Contract.unit_id)
            .join(Contact, Contact.id == Contract.contact_id)
            .join(BrokerCompany, BrokerCompany.id == Commission.broker_company_id)
            .outerjoin(agent, agent.id == Commission.broker_agent_id)
            .outerjoin(approver, approver.id == Commission.approved_by_id)
            .execution_options(include_deleted=True),
        )

    @staticmethod
    def _deleted_filter(stmt: Select[Any]) -> Select[Any]:
        # include_deleted above keeps soft-deleted contacts, units and companies visible on
        # old commissions; the commissions themselves still have to be live.
        return stmt.where(Commission.deleted_at.is_(None))

    @staticmethod
    def _row(row: Any) -> CommissionOut:
        (
            c,
            number,
            contract_status,
            contract_date,
            project_id,
            p_ar,
            p_en,
            unit_code,
            client_ar,
            client_en,
            company_ar,
            company_en,
            agent_ar,
            agent_en,
            approver,
            collected,
        ) = row
        return CommissionOut(
            id=c.id,
            contract_id=c.contract_id,
            contract_number=number,
            contract_status=contract_status,
            contract_date=contract_date,
            project_id=project_id,
            project_name_ar=p_ar,
            project_name_en=p_en,
            unit_code=unit_code,
            client_name_ar=client_ar,
            client_name_en=client_en,
            broker_company_id=c.broker_company_id,
            company_name_ar=company_ar,
            company_name_en=company_en,
            broker_agent_id=c.broker_agent_id,
            agent_name_ar=agent_ar,
            agent_name_en=agent_en,
            commission_rule_id=c.commission_rule_id,
            basis=c.basis,
            base_amount=c.base_amount,
            rate_pct=c.rate_pct,
            amount=c.amount,
            eligible_after_collected_pct=c.eligible_after_collected_pct,
            collected_pct=collected or ZERO,
            status=c.status,
            eligible_at=c.eligible_at,
            approved_at=c.approved_at,
            approved_by_name=approver,
            paid_at=c.paid_at,
            paid_on=c.paid_on,
            payment_reference=c.payment_reference,
            cancelled_at=c.cancelled_at,
            cancel_reason=c.cancel_reason,
            clawback_due_at=c.clawback_due_at,
            clawed_back_on=c.clawed_back_on,
            clawback_reference=c.clawback_reference,
            notes=c.notes,
            created_at=c.created_at,
            version=c.version,
        )

    def _filtered(
        self,
        principal: Principal,
        *,
        status: builtins.list[CommissionStatus] | None = None,
        broker_company_id: uuid.UUID | None = None,
        project_id: uuid.UUID | None = None,
        q: str | None = None,
    ) -> Select[Any]:
        stmt = self._deleted_filter(self._select())
        clause = lead_clause(principal)
        if clause is not None:
            stmt = stmt.where(clause)
        if status:
            stmt = stmt.where(Commission.status.in_(status))
        if broker_company_id is not None:
            stmt = stmt.where(Commission.broker_company_id == broker_company_id)
        if project_id is not None:
            stmt = stmt.where(Contract.project_id == project_id)
        if q and q.strip():
            term = q.strip()
            by_name = and_(
                *(
                    Contact.search_text.like(like_pattern(w), "\\")
                    for w in ar_normalize(term).split()
                )
            )
            stmt = stmt.where(
                or_(
                    Contract.contract_number.ilike(like_pattern(term), "\\"),
                    BrokerCompany.name_ar.ilike(like_pattern(term), "\\"),
                    by_name,
                )
            )
        return stmt

    async def list(
        self,
        principal: Principal,
        params: PageParams,
        sort: str | None,
        **filters: Any,
    ) -> Page[CommissionOut]:
        stmt = self._filtered(principal, **filters)
        rows, total = await paginate_rows(self.session, stmt, params, COMMISSION_SORTER.parse(sort))
        return make_page([self._row(r) for r in rows], total, params)

    async def totals(self, principal: Principal, **filters: Any) -> builtins.list[CommissionTotals]:
        filters.pop("status", None)
        sub = self._filtered(principal, **filters).subquery()
        status_col = sub.c.status
        rows = await self.session.execute(
            select(status_col, func.count(), func.coalesce(func.sum(sub.c.amount), 0)).group_by(
                status_col
            )
        )
        found = {s: (n, a) for s, n, a in rows.all()}
        return [
            CommissionTotals(
                status=s, count=found.get(s, (0, ZERO))[0], amount=found.get(s, (0, ZERO))[1]
            )
            for s in CommissionStatus
        ]

    async def detail(self, principal: Principal, commission_id: uuid.UUID) -> CommissionOut:
        row = (
            await self.session.execute(
                self._filtered(principal).where(Commission.id == commission_id)
            )
        ).first()
        if row is None:
            raise NotFound("Commission not found", code=ErrorCode.COMMISSION_NOT_FOUND)
        return self._row(row)

    async def for_contract(
        self, principal: Principal, contract_id: uuid.UUID
    ) -> CommissionOut | None:
        row = (
            await self.session.execute(
                self._filtered(principal).where(Commission.contract_id == contract_id)
            )
        ).first()
        return self._row(row) if row else None

    async def _lock(self, principal: Principal, commission_id: uuid.UUID) -> Commission:
        await self.detail(principal, commission_id)  # scope check
        commission = await self.session.scalar(
            select(Commission)
            .where(Commission.id == commission_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        assert commission is not None
        return commission

    def _audit(
        self, commission: Commission, before: CommissionStatus, reason: str | None = None
    ) -> None:
        record(
            self.session, AuditAction.STATE_CHANGE, "commissions", commission.id,
            before={"status": before.value}, after={"status": commission.status.value},
            reason=reason,
        )  # fmt: skip

    async def approve(
        self, principal: Principal, commission_id: uuid.UUID, data: CommissionApprove
    ) -> None:
        commission = await self._lock(principal, commission_id)
        check_version(commission.version, data.version)
        if commission.status is not CommissionStatus.ELIGIBLE:
            raise _status_invalid(commission, "approved")
        before = commission.status
        commission.status = CommissionStatus.APPROVED
        commission.approved_at = utcnow()
        commission.approved_by_id = principal.id
        if data.notes:
            commission.notes = data.notes
        self._audit(commission, before, data.notes)
        await self.session.flush()
        await self._tell_broker(Kind.COMMISSION_APPROVED, commission, principal)

    async def _tell_broker(self, kind: Kind, commission: Commission, principal: Principal) -> None:
        contract = await self.session.get(Contract, commission.contract_id)
        assert contract is not None
        await about_contract(
            self.session, kind, contract,
            entity=(EntityType.COMMISSION, commission.id), company_id=commission.broker_company_id,
            actor_id=principal.id, amount=commission.amount,
            reference=commission.payment_reference,
        )  # fmt: skip

    async def pay(
        self, principal: Principal, commission_id: uuid.UUID, data: CommissionPay
    ) -> None:
        commission = await self._lock(principal, commission_id)
        check_version(commission.version, data.version)
        if commission.status is not CommissionStatus.APPROVED:
            raise _status_invalid(commission, "paid")
        if data.paid_on > cairo_today():
            raise ValidationFailed("This date is in the future", extra={"field": "paid_on"})
        before = commission.status
        commission.status = CommissionStatus.PAID
        commission.paid_at = utcnow()
        commission.paid_on = data.paid_on
        commission.payment_reference = data.payment_reference
        self._audit(commission, before)
        await self.session.flush()
        await self._tell_broker(Kind.COMMISSION_PAID, commission, principal)

    async def cancel(
        self, principal: Principal, commission_id: uuid.UUID, data: CommissionCancel
    ) -> None:
        commission = await self._lock(principal, commission_id)
        check_version(commission.version, data.version)
        if commission.status not in (
            CommissionStatus.PENDING,
            CommissionStatus.ELIGIBLE,
            CommissionStatus.APPROVED,
        ):
            raise _status_invalid(commission, "cancelled")
        before = commission.status
        commission.status = CommissionStatus.CANCELLED
        commission.cancelled_at = utcnow()
        commission.cancel_reason = data.reason
        self._audit(commission, before, data.reason)
        await self.session.flush()

    async def clawback(
        self, principal: Principal, commission_id: uuid.UUID, data: CommissionClawback
    ) -> None:
        commission = await self._lock(principal, commission_id)
        check_version(commission.version, data.version)
        if commission.status is not CommissionStatus.CLAWBACK_DUE:
            raise _status_invalid(commission, "clawed back")
        if data.clawed_back_on > cairo_today():
            raise ValidationFailed("This date is in the future", extra={"field": "clawed_back_on"})
        before = commission.status
        commission.status = CommissionStatus.CLAWED_BACK
        commission.clawed_back_at = utcnow()
        commission.clawed_back_on = data.clawed_back_on
        commission.clawback_reference = data.clawback_reference
        self._audit(commission, before)
        await self.session.flush()

    async def adjust(
        self, principal: Principal, commission_id: uuid.UUID, data: CommissionAdjust
    ) -> None:
        commission = await self._lock(principal, commission_id)
        check_version(commission.version, data.version)
        if commission.status not in (CommissionStatus.PENDING, CommissionStatus.ELIGIBLE):
            raise _status_invalid(commission, "changed")
        contract = await self.session.get(Contract, commission.contract_id)
        assert contract is not None
        before = {
            "rate_pct": commission.rate_pct,
            "basis": commission.basis.value,
            "amount": commission.amount,
        }
        if data.basis is not None:
            commission.basis = data.basis
        commission.rate_pct = data.rate_pct
        commission.base_amount = base_for(contract, commission.basis)
        commission.amount = commission_amount(commission.base_amount, commission.rate_pct)
        record(
            self.session, AuditAction.UPDATE, "commissions", commission.id,
            before=before,
            after={"rate_pct": commission.rate_pct, "basis": commission.basis.value,
                   "amount": commission.amount},
            reason=data.reason,
        )  # fmt: skip
        await self.session.flush()


__all__ = [
    "BrokerService",
    "CommissionService",
    "RuleService",
    "collected_pct_expr",
]
