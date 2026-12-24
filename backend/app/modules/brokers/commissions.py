"""The commission engine: which rule applies, the commission a signed contract earns, and
its pending ↔ eligible status as money comes in.

Called from contract signing (:func:`create_for_contract`) and from
:meth:`app.modules.finance.ledger.Ledger.refresh` after every payment change
(:func:`sync_commission`), both inside the caller's locks and transaction.

Rule choice: a rule matches when its project, broker company and unit type are each either
the contract's or empty ("all"), and the contract date falls in its validity. The most
specific match wins (company before project before unit type), then the latest start date.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.modules.brokers.models import (
    OPEN_COMMISSION,
    Commission,
    CommissionBasis,
    CommissionRule,
    CommissionStatus,
)
from app.modules.finance.models import Installment, InstallmentKind, InstallmentStatus
from app.modules.inventory.models import UnitType
from app.modules.leads.models import Lead
from app.modules.notifications.catalog import EntityType, Kind
from app.modules.notifications.events import about_contract
from app.modules.notifications.facts import company_names
from app.modules.sales.models import Contract

ZERO = Decimal(0)
CENT = Decimal("0.01")
HUNDRED = Decimal(100)


def commission_amount(base: Decimal, rate_pct: Decimal) -> Decimal:
    return (base * rate_pct / HUNDRED).quantize(CENT, rounding=ROUND_HALF_UP)


def base_for(contract: Contract, basis: CommissionBasis) -> Decimal:
    return contract.list_price if basis is CommissionBasis.LIST_PRICE else contract.net_price


@dataclass(frozen=True, slots=True)
class RuleKey:
    project_id: uuid.UUID
    broker_company_id: uuid.UUID
    unit_type: UnitType
    on: date


async def matching_rule(session: AsyncSession, key: RuleKey) -> CommissionRule | None:
    specificity = (
        case((CommissionRule.broker_company_id.is_not(None), 4), else_=0)
        + case((CommissionRule.project_id.is_not(None), 2), else_=0)
        + case((CommissionRule.unit_type.is_not(None), 1), else_=0)
    )
    rule: CommissionRule | None = await session.scalar(
        select(CommissionRule)
        .where(
            or_(CommissionRule.project_id.is_(None), CommissionRule.project_id == key.project_id),
            or_(
                CommissionRule.broker_company_id.is_(None),
                CommissionRule.broker_company_id == key.broker_company_id,
            ),
            or_(CommissionRule.unit_type.is_(None), CommissionRule.unit_type == key.unit_type),
            CommissionRule.effective_from <= key.on,
            or_(CommissionRule.effective_to.is_(None), CommissionRule.effective_to >= key.on),
        )
        .order_by(specificity.desc(), CommissionRule.effective_from.desc(), CommissionRule.id)
        .limit(1)
    )
    return rule


async def create_for_contract(
    session: AsyncSession, contract: Contract, lead: Lead, unit_type: UnitType
) -> Commission | None:
    """The commission of a broker lead's contract, at signing. With no matching rule it is
    still created, at 0%, so Finance sees it and sets the agreed rate."""
    if lead.broker_company_id is None:
        return None
    existing = await session.scalar(select(Commission).where(Commission.contract_id == contract.id))
    if existing is not None:
        return existing
    rule = await matching_rule(
        session,
        RuleKey(contract.project_id, lead.broker_company_id, unit_type, contract.contract_date),
    )
    basis = rule.basis if rule else CommissionBasis.NET_PRICE
    rate = rule.rate_pct if rule else ZERO
    base = base_for(contract, basis)
    commission = Commission(
        contract_id=contract.id,
        broker_company_id=lead.broker_company_id,
        broker_agent_id=lead.broker_agent_id,
        commission_rule_id=rule.id if rule else None,
        basis=basis,
        base_amount=base,
        rate_pct=rate,
        amount=commission_amount(base, rate),
        eligible_after_collected_pct=rule.eligible_after_collected_pct if rule else ZERO,
        status=CommissionStatus.PENDING,
    )
    session.add(commission)
    await session.flush()
    return commission


async def collected(session: AsyncSession, contract_id: uuid.UUID) -> Decimal:
    """What the buyer has paid towards the price: installments other than the maintenance
    deposit (penalties and fees are not the price either)."""
    total: Decimal | None = await session.scalar(
        select(func.coalesce(func.sum(Installment.paid_amount), 0)).where(
            Installment.contract_id == contract_id,
            Installment.kind != InstallmentKind.MAINTENANCE,
            Installment.status != InstallmentStatus.CANCELLED,
            Installment.deleted_at.is_(None),
        )
    )
    return total or ZERO


def collected_pct(paid: Decimal, net_price: Decimal) -> Decimal:
    if net_price <= 0:
        return ZERO
    return (paid * HUNDRED / net_price).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


async def sync_commission(session: AsyncSession, contract: Contract) -> Commission | None:
    """Pending ↔ eligible from the share of the price collected. Approved and later
    statuses are decisions and never move back by themselves."""
    commission = await session.scalar(
        select(Commission)
        .where(Commission.contract_id == contract.id, Commission.status.in_(OPEN_COMMISSION))
        .with_for_update()
    )
    if commission is None:
        return None
    pct = collected_pct(await collected(session, contract.id), contract.net_price)
    eligible = pct >= commission.eligible_after_collected_pct
    if eligible and commission.status is CommissionStatus.PENDING:
        commission.status = CommissionStatus.ELIGIBLE
        commission.eligible_at = utcnow()
        await session.flush()
        await about_contract(
            session, Kind.COMMISSION_ELIGIBLE, contract,
            entity=(EntityType.COMMISSION, commission.id), amount=commission.amount,
            **await company_names(session, commission.broker_company_id),
        )  # fmt: skip
    elif not eligible and commission.status is CommissionStatus.ELIGIBLE:
        commission.status = CommissionStatus.PENDING
        commission.eligible_at = None
    await session.flush()
    return commission
