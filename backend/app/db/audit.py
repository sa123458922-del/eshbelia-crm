"""Automatic audit log + actor stamping.

A ``before_flush`` hook inspects every new / changed / deleted ORM object whose class sets
``__audited__ = True`` and writes an ``audit_logs`` row in the *same transaction*:

  create       after = all fields
  update       before/after = changed fields only, changed_fields = their names
  soft_delete  deleted_at went from NULL to a value
  restore      deleted_at went back to NULL
  delete       hard delete, before = all fields

It also fills ``created_by_id`` / ``updated_by_id`` from the session's actor, so nothing
depends on developers remembering to log. Business events (login, approvals, waivers) add
an explicit entry with :func:`record`.
"""

from __future__ import annotations

import enum
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import event, inspect
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import ColumnProperty, Session, UOWTransaction
from sqlalchemy.orm.attributes import get_history

from app.core.context import get_request_id
from app.db.mixins import AUDIT_EXCLUDED_FIELDS, is_sensitive
from app.modules.audit.models import AuditAction, AuditLog

ACTOR_KEY = "actor"
MASK = "***"


@dataclass(frozen=True, slots=True)
class Actor:
    user_id: uuid.UUID | None
    role: str | None = None
    ip: str | None = None
    user_agent: str | None = None

    @classmethod
    def system(cls, name: str = "system") -> Actor:
        return cls(user_id=None, role=name)


def set_actor(session: AsyncSession | Session, actor: Actor) -> None:
    target = session.sync_session if isinstance(session, AsyncSession) else session
    target.info[ACTOR_KEY] = actor


def get_actor(session: Session) -> Actor | None:
    actor = session.info.get(ACTOR_KEY)
    return actor if isinstance(actor, Actor) else None


def to_json(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, list | tuple | set):
        return [to_json(v) for v in value]
    if isinstance(value, dict):
        return {str(k): to_json(v) for k, v in value.items()}
    return str(value)


def _value(key: str, value: Any) -> Any:
    return MASK if is_sensitive(key) and value is not None else to_json(value)


def _is_audited(obj: object) -> bool:
    return bool(getattr(type(obj), "__audited__", False))


def _python_default(attr: ColumnProperty[Any]) -> Any:
    for column in attr.columns:
        default = getattr(column, "default", None)
        if default is not None and default.is_scalar:
            return default.arg
    return None


def _snapshot(obj: object, *, new: bool = False) -> dict[str, Any]:
    """Column values of ``obj``. For a row about to be inserted (``new``), unset columns
    take their scalar Python default (what INSERT will write); columns only the database
    fills (timestamps) are left out rather than recorded as a misleading null."""
    mapper = inspect(obj).mapper
    out: dict[str, Any] = {}
    for attr in mapper.column_attrs:
        if attr.key in AUDIT_EXCLUDED_FIELDS:
            continue
        value = getattr(obj, attr.key)
        if value is None and new:
            value = _python_default(attr)
            if value is None:
                continue
        out[attr.key] = _value(attr.key, value)
    return out


def _diff(obj: object) -> tuple[dict[str, Any], dict[str, Any]]:
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    for attr in inspect(obj).mapper.column_attrs:
        key = attr.key
        if key in AUDIT_EXCLUDED_FIELDS:
            continue
        hist = get_history(obj, key)
        if not hist.has_changes():
            continue
        old = hist.deleted[0] if hist.deleted else None
        new = hist.added[0] if hist.added else None
        if old == new:
            continue
        before[key] = _value(key, old)
        after[key] = _value(key, new)
    return before, after


def _entry(
    actor: Actor | None,
    action: str,
    obj: object,
    *,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    changed: list[str] | None = None,
) -> AuditLog:
    return AuditLog(
        actor_user_id=actor.user_id if actor else None,
        actor_role=actor.role if actor else None,
        action=action,
        entity_type=getattr(obj, "__tablename__", type(obj).__name__),
        entity_id=getattr(obj, "id", None),
        before=before,
        after=after,
        changed_fields=changed,
        request_id=get_request_id(),
        ip=actor.ip if actor else None,
        user_agent=actor.user_agent if actor else None,
    )


@event.listens_for(Session, "before_flush")
def _audit_before_flush(  # noqa: PLR0912 - one pass over new/dirty/deleted is clearest
    session: Session, _ctx: UOWTransaction, _instances: object
) -> None:
    actor = get_actor(session)
    actor_id = actor.user_id if actor else None
    entries: list[AuditLog] = []

    for obj in list(session.new):
        if not _is_audited(obj):
            continue
        if "id" in inspect(obj).mapper.columns and getattr(obj, "id", None) is None:
            obj.id = uuid.uuid4()  # so the log can reference the new row
        if hasattr(obj, "created_by_id") and obj.created_by_id is None:
            obj.created_by_id = actor_id
        if hasattr(obj, "updated_by_id") and obj.updated_by_id is None:
            obj.updated_by_id = actor_id
        entries.append(_entry(actor, AuditAction.CREATE, obj, after=_snapshot(obj, new=True)))

    for obj in list(session.dirty):
        if not _is_audited(obj) or not session.is_modified(obj, include_collections=False):
            continue
        before, after = _diff(obj)
        if not after:
            continue
        if hasattr(obj, "updated_by_id"):
            obj.updated_by_id = actor_id
        action = AuditAction.UPDATE
        if "deleted_at" in after:
            action = AuditAction.RESTORE if after["deleted_at"] is None else AuditAction.SOFT_DELETE
        entries.append(
            _entry(actor, action, obj, before=before, after=after, changed=sorted(after))
        )

    for obj in list(session.deleted):
        if _is_audited(obj):
            entries.append(_entry(actor, AuditAction.DELETE, obj, before=_snapshot(obj)))

    if entries:
        session.add_all(entries)


def record(
    session: AsyncSession | Session,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | None,
    *,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    reason: str | None = None,
    actor: Actor | None = None,
) -> AuditLog:
    """Add an explicit business event (login, approval, waiver...) to the audit log."""
    sync = session.sync_session if isinstance(session, AsyncSession) else session
    who = actor or get_actor(sync)
    log = AuditLog(
        actor_user_id=who.user_id if who else None,
        actor_role=who.role if who else None,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before=to_json(before) if before is not None else None,
        after=to_json(after) if after is not None else None,
        changed_fields=sorted(after) if after else None,
        reason=reason,
        request_id=get_request_id(),
        ip=who.ip if who else None,
        user_agent=who.user_agent if who else None,
    )
    sync.add(log)
    return log
