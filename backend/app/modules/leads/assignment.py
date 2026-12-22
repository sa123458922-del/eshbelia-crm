"""Round-robin lead assignment within a team (PLAN.md §2.3).

The team's cursor row is locked ``FOR UPDATE``, so concurrent captures queue behind each
other and two leads can never both go to "the next" agent. Eligible members are active,
not deleted, in a sales role and accept leads, in a stable order (joined first, then id).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.permissions import SALES_ROLES
from app.modules.leads.models import TeamAssignmentCursor
from app.modules.users.models import Team, User


def pick_next(candidates: list[uuid.UUID], last: uuid.UUID | None) -> uuid.UUID | None:
    """The member after ``last`` in ``candidates``, wrapping around; the first if unknown."""
    if not candidates:
        return None
    if last in candidates:
        return candidates[(candidates.index(last) + 1) % len(candidates)]
    return candidates[0]


async def eligible_members(session: AsyncSession, team_id: uuid.UUID) -> list[uuid.UUID]:
    rows = await session.scalars(
        select(User.id)
        .where(
            User.team_id == team_id,
            User.is_active.is_(True),
            User.accepts_leads.is_(True),
            User.role.in_(SALES_ROLES),
        )
        .order_by(User.created_at, User.id)
    )
    return list(rows)


async def next_assignee(session: AsyncSession, team_id: uuid.UUID) -> uuid.UUID | None:
    """Advance the team's cursor and return who gets the lead (None: nobody eligible)."""
    team = await session.scalar(select(Team.id).where(Team.id == team_id, Team.is_active))
    if team is None:
        return None
    await session.execute(
        insert(TeamAssignmentCursor).values(team_id=team_id).on_conflict_do_nothing()
    )
    cursor = await session.scalar(
        select(TeamAssignmentCursor)
        .where(TeamAssignmentCursor.team_id == team_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert cursor is not None  # inserted above if missing
    chosen = pick_next(await eligible_members(session, team_id), cursor.last_assigned_user_id)
    if chosen is not None:
        cursor.last_assigned_user_id = chosen
        cursor.updated_at = utcnow()
    return chosen
