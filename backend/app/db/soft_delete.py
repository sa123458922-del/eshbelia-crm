"""Hide soft-deleted rows from every ORM SELECT (including relationship loads).

Opt out per statement with ``.execution_options(include_deleted=True)``.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from app.db.mixins import SoftDelete

INCLUDE_DELETED = "include_deleted"


async def get_live[M: SoftDelete](session: AsyncSession, model: type[M], pk: Any) -> M | None:
    """``session.get`` that also hides soft-deleted rows.

    ``Session.get`` answers from the identity map without running SQL, so the
    ``do_orm_execute`` filter below never sees it; an object deleted earlier in the
    same session would otherwise still be returned.
    """
    obj = await session.get(model, pk)
    return None if obj is None or obj.deleted_at is not None else obj


def _not_deleted(cls: Any) -> Any:
    return cls.deleted_at.is_(None)


@event.listens_for(Session, "do_orm_execute")
def _filter_soft_deleted(state: ORMExecuteState) -> None:
    if (
        state.is_select
        and not state.is_column_load
        and not state.execution_options.get(INCLUDE_DELETED, False)
    ):
        state.statement = state.statement.options(
            with_loader_criteria(SoftDelete, _not_deleted, include_aliases=True)
        )
