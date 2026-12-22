"""Contacts and their phone numbers (PLAN.md §2.3).

One person = one contact, however many times they inquire (each inquiry is a lead).

Phone uniqueness lives in the database, without triggers:
- ``phone_numbers`` has one row per E.164 number with its ``is_shared`` flag.
- ``contact_phones`` copies the flag through the composite foreign key
  ``(phone_e164, is_shared) → phone_numbers(phone_e164, is_shared) ON UPDATE CASCADE``.
- A partial unique index allows a number on only one live contact unless it is shared.
  Turning sharing off cascades ``false`` onto every row, so it fails while two contacts
  still use the number.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import Entity, Timestamps, version_column
from app.db.types import live_unique, pg_enum


class PhoneKind(StrEnum):
    MOBILE = "mobile"
    WHATSAPP = "whatsapp"
    LANDLINE = "landline"


# Feeds the trigram index: names and email, Arabic-normalised (ar_normalize is IMMUTABLE).
CONTACT_SEARCH_SQL = (
    "ar_normalize(coalesce(full_name_ar, '') || ' ' || coalesce(full_name_en, '') "
    "|| ' ' || coalesce(email, ''))"
)


class Contact(Entity, Base):
    __tablename__ = "contacts"
    __table_args__ = (
        CheckConstraint(
            "full_name_ar IS NOT NULL OR full_name_en IS NOT NULL", name="name_present"
        ),
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint("preferred_language IN ('ar', 'en')", name="language_valid"),
        CheckConstraint("nationality ~ '^[A-Z]{2}$'", name="nationality_iso2"),
        CheckConstraint(
            "(national_id_enc IS NULL) = (national_id_last4 IS NULL)", name="national_id_pair"
        ),
        CheckConstraint("merged_into_id IS NULL OR deleted_at IS NOT NULL", name="merged_deleted"),
        Index("ix_contacts_email", "email", postgresql_where=text("deleted_at IS NULL")),
        Index("ix_contacts_created_by_id", "created_by_id"),
    )

    full_name_ar: Mapped[str | None] = mapped_column(String(200))
    full_name_en: Mapped[str | None] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(254))
    national_id_enc: Mapped[str | None] = mapped_column(String(200))
    national_id_last4: Mapped[str | None] = mapped_column(String(4))
    nationality: Mapped[str] = mapped_column(
        String(2), nullable=False, default="EG", server_default="EG"
    )
    city: Mapped[str | None] = mapped_column(String(80))
    occupation: Mapped[str | None] = mapped_column(String(120))
    preferred_language: Mapped[str] = mapped_column(
        String(2), nullable=False, default="ar", server_default="ar"
    )
    notes: Mapped[str | None] = mapped_column(Text)
    # Set when a capture matched a shared number with several owners: a person should check it.
    needs_review: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id")
    )
    search_text: Mapped[str] = mapped_column(Text, Computed(CONTACT_SEARCH_SQL, persisted=True))
    version: Mapped[int] = version_column()

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012

    # Soft-deleted phones are hidden by the global soft-delete filter (app.db.soft_delete).
    phones: Mapped[list[ContactPhone]] = relationship(
        back_populates="contact",
        lazy="raise",
        order_by="[ContactPhone.is_primary.desc(), ContactPhone.created_at]",
    )

    @property
    def display_name(self) -> str:
        return self.full_name_ar or self.full_name_en or ""


class PhoneNumber(Timestamps, Base):
    """The registry of every number ever stored, with its "shared number" flag."""

    __tablename__ = "phone_numbers"
    __table_args__ = (
        # Target of the composite FK from contact_phones.
        UniqueConstraint("phone_e164", "is_shared", name="uq_phone_numbers_phone_shared"),
        CheckConstraint("phone_e164 ~ '^\\+[1-9][0-9]{6,14}$'", name="e164_format"),
        CheckConstraint(
            "NOT is_shared OR (shared_reason IS NOT NULL AND shared_at IS NOT NULL)",
            name="shared_has_reason",
        ),
    )

    phone_e164: Mapped[str] = mapped_column(String(20), primary_key=True)
    is_shared: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    shared_reason: Mapped[str | None] = mapped_column(String(300))
    shared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    shared_marked_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )


class ContactPhone(Entity, Base):
    __tablename__ = "contact_phones"
    __table_args__ = (
        ForeignKeyConstraint(
            ["phone_e164", "is_shared"],
            ["phone_numbers.phone_e164", "phone_numbers.is_shared"],
            name="fk_contact_phones_phone_shared",
            onupdate="CASCADE",
        ),
        # One live contact per number, unless the number is flagged as shared.
        live_unique("uq_contact_phones_phone_unshared", "phone_e164", where="NOT is_shared"),
        live_unique("uq_contact_phones_contact_phone", "contact_id", "phone_e164"),
        live_unique("uq_contact_phones_one_primary", "contact_id", where="is_primary"),
        Index("ix_contact_phones_phone_e164", "phone_e164"),
    )

    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id"), nullable=False, index=True
    )
    phone_e164: Mapped[str] = mapped_column(String(20), nullable=False)
    is_shared: Mapped[bool] = mapped_column(Boolean, nullable=False)
    raw_input: Mapped[str | None] = mapped_column(String(40))
    kind: Mapped[PhoneKind] = mapped_column(
        pg_enum(PhoneKind, "phone_kind"),
        nullable=False,
        default=PhoneKind.MOBILE,
        server_default=PhoneKind.MOBILE.value,
    )
    is_primary: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    contact: Mapped[Contact] = relationship(back_populates="phones", lazy="raise")


class ContactMerge(Timestamps, Base):
    """History of merges; append-only (the audit log carries the same event)."""

    __tablename__ = "contact_merges"
    __table_args__ = (CheckConstraint("source_contact_id <> target_contact_id", name="distinct"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    source_contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id"), nullable=False, index=True
    )
    target_contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id"), nullable=False, index=True
    )
    source_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    moved_counts: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    merged_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    merged_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
