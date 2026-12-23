"""Keep a cancellation's refunded total in step with its refund payments.

Shared by the refund endpoint and by payment reversal (a reversed refund reopens what is
still owed), so it imports nothing from the services.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.modules.finance.models import Payment
from app.modules.lifecycle.models import (
    EFFECTIVE_CANCELLATION,
    CancellationStatus,
    ContractCancellation,
)


async def lock_cancellation(
    session: AsyncSession, cancellation_id: uuid.UUID
) -> ContractCancellation:
    return (
        await session.scalars(
            select(ContractCancellation)
            .where(ContractCancellation.id == cancellation_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).one()


async def refunded_total(session: AsyncSession, cancellation_id: uuid.UUID) -> Decimal:
    """Money given back so far: refunds are negative, their reversals positive."""
    value = await session.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.cancellation_id == cancellation_id
        )
    )
    return -Decimal(value or 0)


async def sync_refunded(session: AsyncSession, cancellation: ContractCancellation) -> None:
    """Re-read the refunded total; ``refunded`` exactly when all of the refund is out."""
    if cancellation.status not in EFFECTIVE_CANCELLATION:
        return
    cancellation.refunded_amount = await refunded_total(session, cancellation.id)
    done = cancellation.refunded_amount >= cancellation.refund_amount
    cancellation.status = CancellationStatus.REFUNDED if done else CancellationStatus.APPROVED
    cancellation.refunded_at = (cancellation.refunded_at or utcnow()) if done else None
    await session.flush()
