"""Column mixins shared by every business table (PLAN.md §1).

``Entity`` = UUID primary key + timestamps + created_by/updated_by + soft delete + version.
``created_by_id`` / ``updated_by_id`` are filled automatically from the session's actor
(see app.db.audit), so services never set them by hand.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, declared_attr, mapped_column


class UUIDPrimaryKey:
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Actors:
    @declared_attr
    def created_by_id(cls) -> Mapped[uuid.UUID | None]:
        return mapped_column(
            UUID(as_uuid=True), ForeignKey("users.id", use_alter=True), nullable=True
        )

    @declared_attr
    def updated_by_id(cls) -> Mapped[uuid.UUID | None]:
        return mapped_column(
            UUID(as_uuid=True), ForeignKey("users.id", use_alter=True), nullable=True
        )


class SoftDelete:
    """Rows are never removed; ``deleted_at`` hides them from normal queries
    (see app.db.soft_delete). Pass ``execution_options(include_deleted=True)`` to see them."""

    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @declared_attr
    def deleted_by_id(cls) -> Mapped[uuid.UUID | None]:
        return mapped_column(
            UUID(as_uuid=True), ForeignKey("users.id", use_alter=True), nullable=True
        )

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None


def version_column() -> Mapped[int]:
    """Optimistic locking column. Use in a model as::

        version: Mapped[int] = version_column()
        __mapper_args__ = {"version_id_col": version}

    UPDATEs then include ``WHERE version = :old`` and bump it; a concurrent edit raises
    StaleDataError, which the API maps to 409 VERSION_CONFLICT. Clients send the version
    they edited and services compare it first for a friendlier error.
    """
    return mapped_column(Integer, nullable=False, server_default="1")


class Entity(UUIDPrimaryKey, Timestamps, Actors, SoftDelete):
    """Standard business entity: audited, soft-deletable, actor-stamped."""

    __audited__ = True


# Bookkeeping that isn't a business change: the "notice sent" stamps of phase 9 included.
AUDIT_EXCLUDED_FIELDS: frozenset[str] = frozenset(
    {"updated_at", "updated_by_id", "version", "expiry_notice_at", "due_notice_at"}
)
SENSITIVE_FIELD_SUFFIXES: tuple[str, ...] = (
    "password_hash",
    "_enc",
    "token_hash",
    "key_hash",
    "secret",
)


def is_sensitive(field: str) -> bool:
    return field.endswith(SENSITIVE_FIELD_SUFFIXES)


__all__ = [
    "AUDIT_EXCLUDED_FIELDS",
    "Actors",
    "Entity",
    "SoftDelete",
    "Timestamps",
    "UUIDPrimaryKey",
    "is_sensitive",
    "version_column",
]
