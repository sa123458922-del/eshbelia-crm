"""The daily overdue job (01:00 Cairo): mark late installments overdue and bring every late
penalty up to date (change 3).

It recomputes, never adds, so running it twice or after a missed day gives the same result.
Contracts are taken one at a time with ``SKIP LOCKED``: one being paid right now is skipped
and caught by the next run (a payment refreshes its own contract anyway). The job only ever
adds debt, so it never touches the unit's sold status.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import cairo_today
from app.core.logging import get_logger
from app.modules.finance.ledger import LIVE_CONTRACT, Ledger
from app.modules.finance.models import Installment, InstallmentStatus
from app.modules.finance.schemas import OverdueRunOut
from app.modules.notifications.catalog import Kind
from app.modules.notifications.events import about_contract
from app.modules.sales.models import Contract

log = get_logger(__name__)
OPEN_STATUSES = (
    InstallmentStatus.PENDING,
    InstallmentStatus.PARTIALLY_PAID,
    InstallmentStatus.OVERDUE,
)


async def run_overdue(
    session: AsyncSession, now: datetime, *, today: date | None = None
) -> OverdueRunOut:
    """Process every live contract with an unpaid installment already due; commits after
    each contract so a long run holds no lock for long."""
    today = today or cairo_today(now)
    ids = list(
        (
            await session.scalars(
                select(Installment.contract_id)
                .join(Contract, Contract.id == Installment.contract_id)
                .where(
                    Contract.status.in_(LIVE_CONTRACT),
                    Installment.status.in_(OPEN_STATUSES),
                    Installment.due_date < today,
                )
                .distinct()
            )
        ).all()
    )
    ledger = Ledger(session)
    contracts = overdue = changed = 0
    for contract_id in ids:
        contract = await session.scalar(
            select(Contract)
            .where(Contract.id == contract_id)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        if contract is None or contract.status not in LIVE_CONTRACT:
            await session.rollback()
            continue
        before = {i.id: i.status for i in await ledger.installments(contract.id)}
        changed += await ledger.refresh(contract, None, None, today=today, now=now)
        after = await ledger.installments(contract.id)
        newly = [
            i for i in after
            if i.status is InstallmentStatus.OVERDUE and before.get(i.id) is not i.status
        ]  # fmt: skip
        if newly:
            await about_contract(
                session, Kind.INSTALLMENT_OVERDUE, contract,
                count=len(newly), amount=sum((i.outstanding for i in newly), Decimal(0)),
            )  # fmt: skip
        overdue += len(newly)
        contracts += 1
        await session.commit()
    if contracts:
        log.info(
            "overdue_run", contracts=contracts, newly_overdue=overdue, penalties_changed=changed
        )
    return OverdueRunOut(contracts=contracts, installments_overdue=overdue,
                         penalties_changed=changed)  # fmt: skip
