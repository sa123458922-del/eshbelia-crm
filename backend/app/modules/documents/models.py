"""Uploaded files: signed contracts, receipts, ID scans (PLAN.md §2.4).

The bytes live in a storage backend (a local volume today, S3-compatible later; see
``storage.py``); this table holds what we know about them. Each document belongs to exactly
one record (contact, unit, plot, reservation or contract), which decides who may see it.
"""

from __future__ import annotations

import uuid
from enum import StrEnum

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import Entity, version_column
from app.db.types import pg_enum


class DocumentKind(StrEnum):
    CONTRACT_PDF = "contract_pdf"  # the signed contract scan
    RECEIPT = "receipt"
    NATIONAL_ID = "national_id"
    AGREEMENT = "agreement"
    TRANSFER = "transfer"
    CANCELLATION = "cancellation"
    HANDOVER = "handover"
    OTHER = "other"


class Document(Entity, Base):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            "num_nonnulls(contact_id, contract_id, reservation_id, unit_id, plot_id) = 1",
            name="one_owner",
        ),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        Index("ix_documents_contract", "contract_id", postgresql_where="contract_id IS NOT NULL"),
        Index(
            "ix_documents_reservation",
            "reservation_id",
            postgresql_where="reservation_id IS NOT NULL",
        ),
        Index("ix_documents_contact", "contact_id", postgresql_where="contact_id IS NOT NULL"),
        Index("ix_documents_unit", "unit_id", postgresql_where="unit_id IS NOT NULL"),
        Index("ix_documents_plot", "plot_id", postgresql_where="plot_id IS NOT NULL"),
    )

    kind: Mapped[DocumentKind] = mapped_column(
        pg_enum(DocumentKind, "document_kind"), nullable=False
    )
    storage_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str | None] = mapped_column(String(200))
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id")
    )
    contract_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contracts.id")
    )
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("reservations.id")
    )
    unit_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("units.id"))
    plot_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("plots.id"))
    version: Mapped[int] = version_column()
    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012
