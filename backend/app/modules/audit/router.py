from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from app.api.deps import Principal, SessionDep, require
from app.core.pagination import Page, PageParams, Sorter, make_page, page_params, paginate
from app.core.permissions import Permission
from app.modules.audit.models import AuditAction, AuditLog
from app.modules.users.models import User

router = APIRouter(prefix="/audit-logs", tags=["audit"])

SORTER = Sorter(
    {"occurred_at": AuditLog.occurred_at, "entity_type": AuditLog.entity_type},
    default="-occurred_at",
    tiebreaker=AuditLog.id,
)


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    occurred_at: datetime
    actor_user_id: uuid.UUID | None
    actor_name_ar: str | None = None
    actor_name_en: str | None = None
    actor_role: str | None
    action: str
    entity_type: str
    entity_id: uuid.UUID | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    changed_fields: list[str] | None
    reason: str | None
    request_id: str | None
    ip: str | None


@router.get("", response_model=Page[AuditLogOut])
async def list_audit_logs(
    _: Annotated[Principal, Depends(require(Permission.AUDIT_READ))],
    session: SessionDep,
    pagination: Annotated[PageParams, Depends(page_params)],
    sort: Annotated[str | None, Query()] = None,
    entity_type: Annotated[str | None, Query(max_length=64)] = None,
    entity_id: uuid.UUID | None = None,
    actor_user_id: uuid.UUID | None = None,
    action: AuditAction | None = None,
    occurred_from: datetime | None = None,
    occurred_to: datetime | None = None,
) -> Page[AuditLogOut]:
    stmt = select(AuditLog)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    if actor_user_id:
        stmt = stmt.where(AuditLog.actor_user_id == actor_user_id)
    if action:
        stmt = stmt.where(AuditLog.action == action.value)
    if occurred_from:
        stmt = stmt.where(AuditLog.occurred_at >= occurred_from)
    if occurred_to:
        stmt = stmt.where(AuditLog.occurred_at < occurred_to)

    rows, total = await paginate(session, stmt, pagination, SORTER.parse(sort))

    actor_ids = {r.actor_user_id for r in rows if r.actor_user_id}
    names: dict[uuid.UUID, tuple[str, str | None]] = {}
    if actor_ids:
        result = await session.execute(
            select(User.id, User.full_name_ar, User.full_name_en)
            .where(User.id.in_(actor_ids))
            .execution_options(include_deleted=True)
        )
        names = {row[0]: (row[1], row[2]) for row in result.all()}

    items = []
    for row in rows:
        item = AuditLogOut.model_validate(row)
        if row.actor_user_id in names:
            item.actor_name_ar, item.actor_name_en = names[row.actor_user_id]
        items.append(item)
    return make_page(items, total, pagination)
