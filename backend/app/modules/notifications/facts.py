"""The names and numbers a notice shows, read once when it is written.

A notice keeps a snapshot of them in ``params``: renaming a client later doesn't rewrite
old notices, and reading the bell needs no joins.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.brokers.models import BrokerCompany
from app.modules.contacts.models import Contact
from app.modules.inventory.models import Unit
from app.modules.leads.models import Lead
from app.modules.sales.models import Contract
from app.modules.users.models import User


@dataclass(slots=True)
class Facts:
    params: dict[str, Any] = field(default_factory=dict)
    owner_id: uuid.UUID | None = None  # the lead's assigned agent
    team_id: uuid.UUID | None = None


def names(prefix: str, ar: str | None, en: str | None) -> dict[str, Any]:
    return {f"{prefix}_ar": ar or en, f"{prefix}_en": en or ar}


async def contact_names(
    session: AsyncSession, contact_id: uuid.UUID, prefix: str
) -> dict[str, Any]:
    row = (
        await session.execute(
            select(Contact.full_name_ar, Contact.full_name_en).where(Contact.id == contact_id)
        )
    ).one_or_none()
    return names(prefix, row[0], row[1]) if row else {}


async def user_names(session: AsyncSession, user_id: uuid.UUID | None) -> dict[str, Any]:
    if user_id is None:
        return {}
    row = (
        await session.execute(
            select(User.full_name_ar, User.full_name_en).where(User.id == user_id)
        )
    ).one_or_none()
    return names("actor", row[0], row[1]) if row else {}


async def lead_facts(
    session: AsyncSession, lead_id: uuid.UUID, *, unit_id: uuid.UUID | None = None
) -> Facts:
    row = (
        await session.execute(
            select(Lead.contact_id, Lead.assigned_to_id, Lead.team_id).where(Lead.id == lead_id)
        )
    ).one()
    params = await contact_names(session, row.contact_id, "client")
    if unit_id is not None:
        params["unit"] = await session.scalar(select(Unit.code).where(Unit.id == unit_id))
    return Facts(params, row.assigned_to_id, row.team_id)


async def contract_facts(session: AsyncSession, contract: Contract) -> Facts:
    facts = await lead_facts(session, contract.lead_id, unit_id=contract.unit_id)
    # The current main buyer, which a transfer may have changed since the lead was opened.
    facts.params.update(await contact_names(session, contract.contact_id, "client"))
    facts.params["contract"] = contract.contract_number
    return facts


async def company_names(session: AsyncSession, company_id: uuid.UUID) -> dict[str, Any]:
    row = (
        await session.execute(
            select(BrokerCompany.name_ar, BrokerCompany.name_en).where(
                BrokerCompany.id == company_id
            )
        )
    ).one_or_none()
    return names("broker", row[0], row[1]) if row else {}
