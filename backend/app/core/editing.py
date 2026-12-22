"""Small helpers every service uses when it edits a record.

- ``check_version``: optimistic locking with a friendly 409 before the ORM's own check
- ``updated_fields`` / ``apply_fields``: PATCH semantics (only what the client sent)
- ``soft_delete``: stamp ``deleted_at`` / ``deleted_by_id`` (rows are never removed)
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

from app.core.clock import utcnow
from app.core.errors import Conflict, ErrorCode, ValidationFailed


def check_version(current: int, sent: int) -> None:
    if current != sent:
        raise Conflict(
            "This record was changed by someone else. Reload and try again.",
            code=ErrorCode.VERSION_CONFLICT,
            extra={"current_version": current},
        )


def apply_fields(obj: Any, data: Any, fields: Iterable[str]) -> None:
    for name in fields:
        setattr(obj, name, getattr(data, name))


def updated_fields(data: Any, *, required: Iterable[str] = ()) -> set[str]:
    """Fields the client sent, minus ``version``; rejects explicit nulls on required ones."""
    fields = set(data.model_fields_set) - {"version"}
    for name in required:
        if name in fields and getattr(data, name) is None:
            raise ValidationFailed(f"{name} can't be empty", extra={"field": name})
    return fields


def soft_delete(obj: Any, actor_id: uuid.UUID | None) -> None:
    obj.deleted_at = utcnow()
    obj.deleted_by_id = actor_id
