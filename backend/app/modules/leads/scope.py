"""Which leads and contacts a user may see (PLAN.md §2.1, data scope).

- ALL (admin, sales director, finance, viewer): everything
- TEAM (sales manager): leads of their team, including its unassigned queue, plus their own
- OWN (sales agent): leads assigned to them
- BROKER: nothing here (the broker portal has its own endpoints, phase 7)

A contact is visible when the user may see one of its leads, or created it themselves.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import ColumnElement, exists, false, or_, select

from app.api.deps import Principal
from app.core.permissions import DataScope
from app.modules.contacts.models import Contact
from app.modules.leads.models import Lead


def lead_clause(principal: Principal) -> ColumnElement[bool] | None:
    """A WHERE clause on ``Lead`` limiting rows to the caller's scope; None means all."""
    scope = principal.scope
    if scope is DataScope.ALL:
        return None
    if scope is DataScope.TEAM and principal.user.team_id is not None:
        return or_(Lead.team_id == principal.user.team_id, Lead.assigned_to_id == principal.id)
    if scope in (DataScope.TEAM, DataScope.OWN):
        return Lead.assigned_to_id == principal.id
    return false()


def contact_clause(principal: Principal) -> ColumnElement[bool] | None:
    """A WHERE clause on ``Contact`` limiting rows to the caller's scope; None means all."""
    leads = lead_clause(principal)
    if leads is None:
        return None
    visible_lead = exists(
        select(Lead.id).where(
            Lead.contact_id == Contact.id,
            Lead.deleted_at.is_(None),
            leads,
        )
    )
    return or_(Contact.created_by_id == principal.id, visible_lead)


def scoped(stmt: Any, clause: ColumnElement[bool] | None) -> Any:
    return stmt if clause is None else stmt.where(clause)
