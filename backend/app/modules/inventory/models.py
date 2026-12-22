"""Projects and inventory (PLAN.md §2.2).

project → plots (owned outright or with land-owner partners) → buildings → floors → units.
``project_id`` is copied onto buildings and units for filtering; composite foreign keys
(``(plot_id, project_id)``, ``(building_id, project_id)``, ``(floor_id, building_id)``) make it
impossible for those copies to disagree with the parent.

``units.status`` belongs to the database: a CHECK ties ``owner_share`` to ``land_owner_id`` and
the ``trg_units_status_guard`` trigger rejects any status the rest of the data doesn't imply.
Phase 5 extends that trigger with holds, reservations and contracts (``unit_occupancy``).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID, ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import Entity, Timestamps, UUIDPrimaryKey, version_column


class ProjectStatus(StrEnum):
    PLANNING = "planning"
    UNDER_CONSTRUCTION = "under_construction"
    DELIVERING = "delivering"
    DELIVERED = "delivered"


class PlotOwnership(StrEnum):
    OWNED = "owned"
    PARTNERSHIP = "partnership"


class BuildingStatus(StrEnum):
    PLANNED = "planned"
    EXCAVATION = "excavation"
    STRUCTURE = "structure"
    FINISHING = "finishing"
    DELIVERED = "delivered"


class UnitType(StrEnum):
    APARTMENT = "apartment"
    DUPLEX = "duplex"
    PENTHOUSE = "penthouse"
    ROOF = "roof"
    COMMERCIAL = "commercial"


class UnitView(StrEnum):
    STREET = "street"
    GARDEN = "garden"
    CORNER = "corner"
    BACK = "back"
    MAIN_ROAD = "main_road"
    OTHER = "other"


class Finishing(StrEnum):
    CORE_SHELL = "core_shell"
    SEMI_FINISHED = "semi_finished"
    FULLY_FINISHED = "fully_finished"
    SUPER_LUX = "super_lux"


class UnitStatus(StrEnum):
    AVAILABLE = "available"
    ON_HOLD = "on_hold"
    RESERVED = "reserved"
    CONTRACTED = "contracted"
    SOLD = "sold"
    DELIVERED = "delivered"
    OWNER_SHARE = "owner_share"


class PriceListStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    ARCHIVED = "archived"


def pg_enum(enum: type[StrEnum], name: str) -> Enum:
    return Enum(
        enum,
        name=name,
        values_callable=lambda e: [member.value for member in e],
        validate_strings=True,
    )


MONEY = Numeric(14, 2)
AREA = Numeric(10, 2)


def _live_unique(name: str, *columns: Any) -> Index:
    """Business uniqueness among rows that aren't soft-deleted (PLAN.md §1)."""
    return Index(name, *columns, unique=True, postgresql_where=text("deleted_at IS NULL"))


class Project(Entity, Base):
    __tablename__ = "projects"
    __table_args__ = (
        _live_unique("uq_projects_code", func.lower(text("code"))),
        CheckConstraint(
            "expected_delivery_date IS NULL OR launch_date IS NULL "
            "OR expected_delivery_date >= launch_date",
            name="delivery_after_launch",
        ),
    )

    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name_ar: Mapped[str] = mapped_column(String(160), nullable=False)
    name_en: Mapped[str | None] = mapped_column(String(160))
    city: Mapped[str] = mapped_column(String(80), nullable=False)
    district: Mapped[str | None] = mapped_column(String(120))
    address: Mapped[str | None] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[ProjectStatus] = mapped_column(
        pg_enum(ProjectStatus, "project_status"),
        nullable=False,
        default=ProjectStatus.PLANNING,
        server_default=ProjectStatus.PLANNING.value,
    )
    launch_date: Mapped[date | None] = mapped_column(Date)
    expected_delivery_date: Mapped[date | None] = mapped_column(Date)
    lat: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    lng: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    version: Mapped[int] = version_column()

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class LandOwner(Entity, Base):
    """A partner who contributed land in exchange for a share of the built units."""

    __tablename__ = "land_owners"
    __table_args__ = (
        CheckConstraint(
            "(national_id_enc IS NULL) = (national_id_last4 IS NULL)", name="national_id_pair"
        ),
    )

    full_name_ar: Mapped[str] = mapped_column(String(200), nullable=False)
    full_name_en: Mapped[str | None] = mapped_column(String(200))
    phone_e164: Mapped[str | None] = mapped_column(String(20))
    national_id_enc: Mapped[str | None] = mapped_column(String(200))
    national_id_last4: Mapped[str | None] = mapped_column(String(4))
    notes: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = version_column()

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class Plot(Entity, Base):
    __tablename__ = "plots"
    __table_args__ = (
        _live_unique("uq_plots_project_code", "project_id", func.lower(text("code"))),
        # Target of the composite FK from buildings.
        UniqueConstraint("id", "project_id", name="uq_plots_id_project"),
        CheckConstraint("area_m2 > 0", name="area_positive"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    plot_number: Mapped[str | None] = mapped_column(String(40))
    area_m2: Mapped[Decimal] = mapped_column(AREA, nullable=False)
    ownership: Mapped[PlotOwnership] = mapped_column(
        pg_enum(PlotOwnership, "plot_ownership"),
        nullable=False,
        default=PlotOwnership.OWNED,
        server_default=PlotOwnership.OWNED.value,
    )
    notes: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = version_column()

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class PlotPartnership(Entity, Base):
    __tablename__ = "plot_partnerships"
    __table_args__ = (
        _live_unique("uq_plot_partnerships_plot_owner", "plot_id", "land_owner_id"),
        CheckConstraint("owner_share_pct > 0 AND owner_share_pct <= 100", name="share_pct_range"),
    )

    plot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("plots.id"), nullable=False, index=True
    )
    land_owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("land_owners.id"), nullable=False, index=True
    )
    owner_share_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    agreement_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = version_column()

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012

    land_owner: Mapped[LandOwner] = relationship(lazy="raise")


class Building(Entity, Base):
    __tablename__ = "buildings"
    __table_args__ = (
        _live_unique("uq_buildings_project_code", "project_id", func.lower(text("code"))),
        UniqueConstraint("id", "project_id", name="uq_buildings_id_project"),
        ForeignKeyConstraint(
            ["plot_id", "project_id"],
            ["plots.id", "plots.project_id"],
            name="fk_buildings_plot_project",
        ),
        CheckConstraint("floors_above BETWEEN 0 AND 60", name="floors_above_range"),
        CheckConstraint("floors_below BETWEEN 0 AND 5", name="floors_below_range"),
    )

    plot_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name_ar: Mapped[str | None] = mapped_column(String(120))
    name_en: Mapped[str | None] = mapped_column(String(120))
    floors_above: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    floors_below: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    has_roof: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    status: Mapped[BuildingStatus] = mapped_column(
        pg_enum(BuildingStatus, "building_status"),
        nullable=False,
        default=BuildingStatus.PLANNED,
        server_default=BuildingStatus.PLANNED.value,
    )
    delivery_date: Mapped[date | None] = mapped_column(Date)
    version: Mapped[int] = version_column()

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class Floor(Entity, Base):
    """Levels: -n basements, 0 ground, 1..n upper floors, top+1 roof. Created with the
    building and kept in step with its floor counts; only labels are edited by hand."""

    __tablename__ = "floors"
    __table_args__ = (
        _live_unique("uq_floors_building_level", "building_id", "level"),
        UniqueConstraint("id", "building_id", name="uq_floors_id_building"),
        CheckConstraint("level BETWEEN -5 AND 61", name="level_range"),
    )

    building_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("buildings.id"), nullable=False, index=True
    )
    level: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    is_roof: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    label_ar: Mapped[str] = mapped_column(String(60), nullable=False)
    label_en: Mapped[str | None] = mapped_column(String(60))
    version: Mapped[int] = version_column()

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class Unit(Entity, Base):
    __tablename__ = "units"
    __table_args__ = (
        _live_unique("uq_units_project_code", "project_id", func.lower(text("code"))),
        ForeignKeyConstraint(
            ["building_id", "project_id"],
            ["buildings.id", "buildings.project_id"],
            name="fk_units_building_project",
        ),
        ForeignKeyConstraint(
            ["floor_id", "building_id"],
            ["floors.id", "floors.building_id"],
            name="fk_units_floor_building",
        ),
        CheckConstraint(
            "(status = 'owner_share') = (land_owner_id IS NOT NULL)", name="owner_share_owner"
        ),
        CheckConstraint("area_m2 > 0", name="area_positive"),
        CheckConstraint(
            "net_area_m2 IS NULL OR (net_area_m2 > 0 AND net_area_m2 <= area_m2)",
            name="net_area_range",
        ),
        CheckConstraint("outdoor_area_m2 >= 0", name="outdoor_area_nonnegative"),
        CheckConstraint("floors_span BETWEEN 1 AND 3", name="floors_span_range"),
        CheckConstraint("(price_per_m2 IS NULL) = (total_price IS NULL)", name="price_pair"),
        CheckConstraint("total_price IS NULL OR total_price > 0", name="price_positive"),
        Index("ix_units_project_status", "project_id", "status"),
        Index("ix_units_building_id", "building_id"),
        Index("ix_units_floor_id", "floor_id"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False
    )
    building_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    floor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(30), nullable=False)
    unit_type: Mapped[UnitType] = mapped_column(pg_enum(UnitType, "unit_type"), nullable=False)
    floors_span: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=1, server_default="1"
    )
    area_m2: Mapped[Decimal] = mapped_column(AREA, nullable=False)
    net_area_m2: Mapped[Decimal | None] = mapped_column(AREA)
    # Private garden (ground floor) or roof terrace, priced at its own rate.
    outdoor_area_m2: Mapped[Decimal] = mapped_column(
        AREA, nullable=False, default=Decimal(0), server_default="0"
    )
    bedrooms: Mapped[int | None] = mapped_column(SmallInteger)
    bathrooms: Mapped[int | None] = mapped_column(SmallInteger)
    view: Mapped[UnitView | None] = mapped_column(pg_enum(UnitView, "unit_view"))
    finishing: Mapped[Finishing] = mapped_column(
        pg_enum(Finishing, "unit_finishing"),
        nullable=False,
        default=Finishing.SEMI_FINISHED,
        server_default=Finishing.SEMI_FINISHED.value,
    )
    status: Mapped[UnitStatus] = mapped_column(
        pg_enum(UnitStatus, "unit_status"),
        nullable=False,
        default=UnitStatus.AVAILABLE,
        server_default=UnitStatus.AVAILABLE.value,
    )
    land_owner_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("land_owners.id"), index=True
    )
    # Cached from the active price list (refreshed on activation). Sales snapshot these.
    price_per_m2: Mapped[Decimal | None] = mapped_column(MONEY)
    total_price: Mapped[Decimal | None] = mapped_column(MONEY)
    price_list_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("price_lists.id", use_alter=True)
    )
    handed_over_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = version_column()

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012

    land_owner: Mapped[LandOwner | None] = relationship(lazy="raise")


class PriceList(Entity, Base):
    __tablename__ = "price_lists"
    __table_args__ = (
        UniqueConstraint("project_id", "number", name="uq_price_lists_project_number"),
        # Two active lists of one project can never cover the same day.
        ExcludeConstraint(
            ("project_id", "="),
            (text("daterange(effective_from, effective_to, '[]')"), "&&"),
            name="ex_price_lists_active_overlap",
            using="gist",
            where=text("status = 'active' AND deleted_at IS NULL"),
        ),
        CheckConstraint(
            "status = 'draft' OR effective_from IS NOT NULL", name="effective_from_when_live"
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_from IS NULL OR effective_to >= effective_from",
            name="effective_range",
        ),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), nullable=False, index=True
    )
    # 1, 2, 3… per project: "price list v3".
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[PriceListStatus] = mapped_column(
        pg_enum(PriceListStatus, "price_list_status"),
        nullable=False,
        default=PriceListStatus.DRAFT,
        server_default=PriceListStatus.DRAFT.value,
    )
    effective_from: Mapped[date | None] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    rules: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    notes: Mapped[str | None] = mapped_column(Text)
    approved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = version_column()

    __mapper_args__ = {"version_id_col": version}  # noqa: RUF012


class PriceListItem(UUIDPrimaryKey, Timestamps, Base):
    """One unit's price in one list. Not audited row by row (a generated list has hundreds);
    the service records one audit event per generation and per manual edit instead."""

    __tablename__ = "price_list_items"
    __table_args__ = (
        UniqueConstraint("price_list_id", "unit_id", name="uq_price_list_items_list_unit"),
        CheckConstraint("price_per_m2 > 0 AND total_price > 0", name="prices_positive"),
    )

    price_list_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("price_lists.id", ondelete="CASCADE"), nullable=False
    )
    unit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("units.id"), nullable=False, index=True
    )
    price_per_m2: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    total_price: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    is_manual: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
