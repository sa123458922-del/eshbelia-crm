"""Short helpers for the services that raise notices about a lead or a contract.

They fill in the names and numbers (``facts``) and the recipients: by default the lead's
assigned agent for a kind addressed to named people, or the kind's audience otherwise.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Role
from app.modules.activities.models import Activity
from app.modules.notifications.catalog import CATALOG, Audience, EntityType, Kind
from app.modules.notifications.facts import contract_facts, lead_facts, user_names
from app.modules.notifications.service import Notice, notify
from app.modules.sales.models import Contract

Recipients = tuple[uuid.UUID | None, ...]


def _recipients(kind: Kind, to: Recipients | None, owner: uuid.UUID | None) -> Recipients:
    if to is not None:
        return to
    return (owner,) if CATALOG[kind].audience is Audience.NAMED else ()


async def about_lead(
    session: AsyncSession,
    kind: Kind,
    lead_id: uuid.UUID,
    *,
    to: Recipients | None = None,
    actor_id: uuid.UUID | None = None,
    unit_id: uuid.UUID | None = None,
    **extra: Any,
) -> int:
    facts = await lead_facts(session, lead_id, unit_id=unit_id)
    return await notify(
        session,
        Notice(
            kind, EntityType.LEAD, lead_id,
            {**facts.params, **await user_names(session, actor_id), **extra},
            to=_recipients(kind, to, facts.owner_id),
            actor_id=actor_id,
            team_id=facts.team_id,
        ),
    )  # fmt: skip


async def about_contract(
    session: AsyncSession,
    kind: Kind,
    contract: Contract,
    *,
    to: Recipients | None = None,
    actor_id: uuid.UUID | None = None,
    roles: frozenset[Role] | None = None,
    company_id: uuid.UUID | None = None,
    entity: tuple[EntityType, uuid.UUID] | None = None,
    **extra: Any,
) -> int:
    facts = await contract_facts(session, contract)
    entity_type, entity_id = entity or (EntityType.CONTRACT, contract.id)
    return await notify(
        session,
        Notice(
            kind, entity_type, entity_id,
            {**facts.params, **await user_names(session, actor_id), **extra},
            to=_recipients(kind, to, facts.owner_id),
            actor_id=actor_id,
            team_id=facts.team_id,
            roles=roles,
            company_id=company_id,
        ),
    )  # fmt: skip


def task_notice(
    kind: Kind, task: Activity, *, actor_id: uuid.UUID | None = None, **extra: Any
) -> Notice:
    """A task opens its lead when it has one, else the agenda."""
    entity = (EntityType.LEAD, task.lead_id) if task.lead_id else (EntityType.TASK, task.id)
    return Notice(
        kind, entity[0], entity[1],
        {"subject": task.subject, "at": task.due_at, **extra},
        to=(task.assigned_to_id,),
        actor_id=actor_id,
    )  # fmt: skip
