"""API clients: systems that post leads to the public capture API (PLAN.md §2.1, §4).

A key looks like ``esk_<prefix>_<secret>``. Only an HMAC of the whole key is stored; the
prefix finds the row. Clients that can sign requests (the WhatsApp bot) also get an HMAC
secret, stored encrypted because the server needs it back to verify signatures.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, String, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import Entity, version_column
from app.db.types import live_unique, pg_enum
from app.modules.leads.models import LeadSource


class ApiClient(Entity, Base):
    __tablename__ = "api_clients"
    __table_args__ = (
        live_unique("uq_api_clients_key_prefix", "key_prefix"),
        CheckConstraint("cardinality(scopes) > 0", name="has_scopes"),
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    hmac_secret_enc: Mapped[str | None] = mapped_column(String(300))
    scopes: Mapped[list[str]] = mapped_column(ARRAY(String(40)), nullable=False)
    default_source: Mapped[LeadSource] = mapped_column(
        pg_enum(LeadSource, "lead_source"), nullable=False
    )
    notes: Mapped[str | None] = mapped_column(Text)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = version_column()

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012

    @property
    def is_active(self) -> bool:
        return self.revoked_at is None

    @property
    def signed(self) -> bool:
        return self.hmac_secret_enc is not None
