"""Pagination and sorting shared by every list endpoint.

Query parameters:
  page=1&size=25            1-based page, size capped at 100
  sort=-created_at,name     comma-separated, '-' for descending, whitelisted per endpoint
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Annotated, Any

from fastapi import Query
from pydantic import BaseModel, Field
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.errors import ErrorCode, ValidationFailed

MAX_PAGE_SIZE = 100


class PageParams(BaseModel):
    page: int = Field(default=1, ge=1)
    size: int = Field(default=25, ge=1, le=MAX_PAGE_SIZE)

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.size


def page_params(
    page: Annotated[int, Query(ge=1, description="1-based page number")] = 1,
    size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE, description="Items per page")] = 25,
) -> PageParams:
    return PageParams(page=page, size=size)


class Page[T](BaseModel):
    items: list[T]
    total: int
    page: int
    size: int
    pages: int


class Sorter:
    """Parses a ``sort`` query string against a whitelist of columns.

    ``tiebreaker`` (usually the primary key) is always appended so pages are stable.
    """

    def __init__(
        self,
        fields: Mapping[str, ColumnElement[Any] | Any],
        default: str,
        tiebreaker: ColumnElement[Any] | Any,
    ) -> None:
        self.fields = dict(fields)
        self.default = default
        self.tiebreaker = tiebreaker
        self.parse(default)  # fail fast on a bad default

    @property
    def allowed(self) -> list[str]:
        return sorted(self.fields)

    def parse(self, sort: str | None) -> list[ColumnElement[Any]]:
        clauses: list[ColumnElement[Any]] = []
        for raw in (sort or self.default).split(","):
            token = raw.strip()
            if not token:
                continue
            desc = token.startswith("-")
            name = token.lstrip("-+")
            column = self.fields.get(name)
            if column is None:
                raise ValidationFailed(
                    f"Cannot sort by '{name}'. Allowed: {', '.join(self.allowed)}",
                    code=ErrorCode.INVALID_SORT,
                    extra={"allowed": self.allowed},
                )
            clauses.append(column.desc().nulls_last() if desc else column.asc().nulls_last())
        clauses.append(self.tiebreaker.asc())
        return clauses


async def paginate[M](
    session: AsyncSession,
    stmt: Select[M],
    params: PageParams,
    order_by: Sequence[ColumnElement[Any]] = (),
) -> tuple[list[M], int]:
    """Run ``stmt`` for one page. Returns (rows, total)."""
    count_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
    total = (await session.execute(count_stmt)).scalar_one()
    rows = (
        await session.execute(stmt.order_by(*order_by).limit(params.size).offset(params.offset))
    ).scalars()
    return list(rows.unique()), total


async def paginate_rows(
    session: AsyncSession,
    stmt: Select[Any],
    params: PageParams,
    order_by: Sequence[ColumnElement[Any]] = (),
) -> tuple[list[Any], int]:
    """Like :func:`paginate` for a select of several columns: returns whole rows."""
    count_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
    total = (await session.execute(count_stmt)).scalar_one()
    result = await session.execute(
        stmt.order_by(*order_by).limit(params.size).offset(params.offset)
    )
    return list(result.unique().all()), total


def make_page[T](items: list[T], total: int, params: PageParams) -> Page[T]:
    return Page[T](
        items=items,
        total=total,
        page=params.page,
        size=params.size,
        pages=math.ceil(total / params.size) if total else 0,
    )
