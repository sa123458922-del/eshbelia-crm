"""In-app notifications, their email delivery, and each user's choices (PLAN.md §2.6, Phase 9).

A notification is written in the same transaction as the event it reports, so a rolled-back
change never notifies anyone. Email goes out afterwards from the same row (an outbox): the
``notifications.send_emails`` job picks rows whose ``email_status`` is pending.

Notifications are not business records: they are not audited and carry no version.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import Actors, SoftDelete, Timestamps, UUIDPrimaryKey
from app.db.types import pg_enum


class EmailStatus(StrEnum):
    NONE = "none"  # not wanted
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"  # gave up after MAX_EMAIL_ATTEMPTS


class Notification(UUIDPrimaryKey, Timestamps, Actors, SoftDelete, Base):
    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint("in_app OR email_status <> 'none'", name="delivered_somewhere"),
        CheckConstraint(
            "(email_status = 'sent') = (emailed_at IS NOT NULL)", name="emailed_when_sent"
        ),
        Index(
            "ix_notifications_user_unread",
            "user_id",
            "created_at",
            postgresql_where=text("deleted_at IS NULL AND in_app AND read_at IS NULL"),
        ),
        Index("ix_notifications_user_created", "user_id", "created_at"),
        Index(
            "ix_notifications_email_pending",
            "created_at",
            postgresql_where=text("email_status = 'pending'"),
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(60), nullable=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    entity_type: Mapped[str] = mapped_column(String(20), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    in_app: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email_status: Mapped[EmailStatus] = mapped_column(
        pg_enum(EmailStatus, "notification_email_status"),
        nullable=False,
        default=EmailStatus.NONE,
        server_default=EmailStatus.NONE.value,
    )
    email_attempts: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default=text("0")
    )
    email_error: Mapped[str | None] = mapped_column(Text)
    emailed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class NotificationPreference(Timestamps, Actors, Base):
    """A user's choice for one kind; a kind without a row uses the catalogue's default."""

    __tablename__ = "notification_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(String(60), primary_key=True)
    in_app: Mapped[bool] = mapped_column(Boolean, nullable=False)
    email: Mapped[bool] = mapped_column(Boolean, nullable=False)
