"""Column types and index helpers shared by the domain models (PLAN.md §1)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from sqlalchemy import Enum, Index, Numeric, text

MONEY = Numeric(14, 2)
AREA = Numeric(10, 2)


def pg_enum(enum: type[StrEnum], name: str) -> Enum:
    """A native Postgres enum stored by value (``'walk_in'``, not ``'WALK_IN'``)."""
    return Enum(
        enum,
        name=name,
        values_callable=lambda e: [member.value for member in e],
        validate_strings=True,
    )


def live_unique(name: str, *columns: Any, where: str | None = None) -> Index:
    """Business uniqueness among rows that aren't soft-deleted (PLAN.md §1)."""
    condition = "deleted_at IS NULL" if where is None else f"deleted_at IS NULL AND ({where})"
    return Index(name, *columns, unique=True, postgresql_where=text(condition))
