from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.permissions import Role
from app.db.base import Base
from app.db.mixins import Entity, version_column

role_enum = Enum(
    Role,
    name="user_role",
    values_callable=lambda enum: [member.value for member in enum],
    validate_strings=True,
)


class Team(Entity, Base):
    __tablename__ = "teams"
    __table_args__ = (
        Index(
            "uq_teams_name_ar",
            func.lower("name_ar"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    name_ar: Mapped[str] = mapped_column(String(120), nullable=False)
    name_en: Mapped[str | None] = mapped_column(String(120))
    manager_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", use_alter=True, name="fk_teams_manager_id")
    )
    director_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", use_alter=True, name="fk_teams_director_id")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    version: Mapped[int] = version_column()

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012

    manager: Mapped[User | None] = relationship(foreign_keys=[manager_id], lazy="raise")
    director: Mapped[User | None] = relationship(foreign_keys=[director_id], lazy="raise")
    members: Mapped[list[User]] = relationship(
        back_populates="team", foreign_keys="User.team_id", lazy="raise"
    )


class User(Entity, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint("locale IN ('ar', 'en')", name="locale_valid"),
        Index(
            "uq_users_email",
            "email",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_users_team_id", "team_id"),
        Index("ix_users_role", "role"),
        # A broker user logs in as exactly one broker agent, and only broker users do.
        CheckConstraint(
            "(role = 'broker') = (broker_agent_id IS NOT NULL)", name="broker_has_agent"
        ),
        Index(
            "uq_users_broker_agent",
            "broker_agent_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL AND broker_agent_id IS NOT NULL"),
        ),
    )

    email: Mapped[str] = mapped_column(String(254), nullable=False)
    phone_e164: Mapped[str | None] = mapped_column(String(20))
    full_name_ar: Mapped[str] = mapped_column(String(200), nullable=False)
    full_name_en: Mapped[str | None] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[Role] = mapped_column(role_enum, nullable=False)
    team_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("teams.id", name="fk_users_team_id")
    )
    broker_agent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("broker_agents.id", use_alter=True, name="fk_users_broker_agent_id"),
    )
    accepts_leads: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    locale: Mapped[str] = mapped_column(
        String(2), nullable=False, default="ar", server_default="ar"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = version_column()

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012

    team: Mapped[Team | None] = relationship(
        back_populates="members", foreign_keys=[team_id], lazy="raise"
    )

    @property
    def display_name(self) -> str:
        return self.full_name_ar
