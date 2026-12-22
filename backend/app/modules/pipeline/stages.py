"""The lead stage machine: every stage change goes through :func:`move`.

- people move leads between the *manual* stages (new … negotiation, and lost)
- reservation, contract and won are set only by sales events (Phase 5); a lead in one of
  them can't be moved by hand either (PLAN.md §2.3, change 5)
- sales activity advances a lead automatically, never backwards: the first real
  conversation moves a new lead to contacted, a completed site visit to site_visit
- every change writes one ``lead_stage_history`` row with the time spent in the previous
  stage, so funnel and "days in stage" reports read a single table
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.modules.leads.models import Lead, LeadStage
from app.modules.pipeline.models import LeadStageHistory

SYSTEM_STAGES = frozenset({LeadStage.RESERVATION, LeadStage.CONTRACT, LeadStage.WON})

# The forward path of a sale; ``lost`` sits outside it.
FUNNEL: tuple[LeadStage, ...] = (
    LeadStage.NEW,
    LeadStage.CONTACTED,
    LeadStage.QUALIFIED,
    LeadStage.SITE_VISIT,
    LeadStage.NEGOTIATION,
    LeadStage.RESERVATION,
    LeadStage.CONTRACT,
    LeadStage.WON,
)


def is_manual(stage: LeadStage) -> bool:
    return stage not in SYSTEM_STAGES


def record_creation(session: AsyncSession, lead: Lead, actor_id: uuid.UUID | None) -> None:
    """The first history row (``None → new``); call once the lead has its id."""
    session.add(
        LeadStageHistory(
            lead_id=lead.id,
            from_stage=None,
            to_stage=lead.stage,
            changed_by_id=actor_id,
            changed_at=lead.stage_changed_at,
        )
    )


def move(
    session: AsyncSession,
    lead: Lead,
    to: LeadStage,
    *,
    actor_id: uuid.UUID | None,
    system: bool = False,
    lost_reason_id: uuid.UUID | None = None,
    lost_notes: str | None = None,
    note: str | None = None,
) -> LeadStageHistory | None:
    """Change the stage (no checks: callers enforce who may). None when already there."""
    if lead.stage == to:
        return None
    now = utcnow()
    entry = LeadStageHistory(
        lead_id=lead.id,
        from_stage=lead.stage,
        to_stage=to,
        changed_by_id=actor_id,
        changed_at=now,
        seconds_in_prev_stage=max(0, int((now - lead.stage_changed_at).total_seconds())),
        lost_reason_id=lost_reason_id if to is LeadStage.LOST else None,
        note=note,
        is_system=system,
    )
    session.add(entry)
    lead.stage = to
    lead.stage_changed_at = now
    if to is LeadStage.LOST:
        lead.lost_reason_id = lost_reason_id
        lead.lost_notes = lost_notes
    else:
        lead.lost_reason_id = None
        lead.lost_notes = None
    return entry


def advance(
    session: AsyncSession, lead: Lead, to: LeadStage, *, actor_id: uuid.UUID | None
) -> LeadStageHistory | None:
    """Move forward to ``to`` if the lead is behind it on the funnel; never backwards and
    never out of ``lost`` (a closed lead is reopened by a person, on purpose)."""
    if lead.stage not in FUNNEL or FUNNEL.index(lead.stage) >= FUNNEL.index(to):
        return None
    return move(session, lead, to, actor_id=actor_id, system=True)
