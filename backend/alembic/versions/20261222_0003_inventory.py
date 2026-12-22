"""Projects and inventory (PLAN.md §2.2).

- projects, land_owners (national ID encrypted at rest, last 4 digits in clear)
- plots, plot_partnerships, buildings, floors, units: composite FKs keep the copied
  project_id/building_id consistent with the parent rows
- price_lists (exclusion constraint: active lists of a project never overlap in time) and
  price_list_items
- trg_units_status_guard: units.status must match what the data implies. Until Phase 5 adds
  unit_occupancy that is owner_share when a land owner is set, otherwise available.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-22 11:00:16.879810+00:00
"""

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Phase 5 replaces units_expected_status() to also read unit_occupancy; the trigger stays.
UNITS_STATUS_GUARD = """
CREATE OR REPLACE FUNCTION units_expected_status(unit_row units) RETURNS unit_status
LANGUAGE sql STABLE AS $$
  SELECT CASE WHEN unit_row.land_owner_id IS NOT NULL
              THEN 'owner_share'::unit_status
              ELSE 'available'::unit_status END
$$;

CREATE OR REPLACE FUNCTION units_status_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
  expected unit_status := units_expected_status(NEW);
BEGIN
  IF NEW.status IS DISTINCT FROM expected THEN
    RAISE EXCEPTION 'unit_status_inconsistent: unit % status % but expected %',
      NEW.id, NEW.status, expected
      USING ERRCODE = 'check_violation', CONSTRAINT = 'trg_units_status_guard';
  END IF;
  RETURN NEW;
END
$$;

CREATE TRIGGER trg_units_status_guard
  BEFORE INSERT OR UPDATE OF status, land_owner_id ON units
  FOR EACH ROW EXECUTE FUNCTION units_status_guard();
"""

PRICE_LIST_OVERLAP = """
ALTER TABLE price_lists ADD CONSTRAINT ex_price_lists_active_overlap
  EXCLUDE USING gist (project_id WITH =, daterange(effective_from, effective_to, '[]') WITH &&)
  WHERE (status = 'active' AND deleted_at IS NULL)
"""


def _has_btree_gist() -> bool:
    row = op.get_bind().execute(sa.text("SELECT 1 FROM pg_extension WHERE extname = 'btree_gist'"))
    return row.first() is not None


def _add_price_list_overlap_constraint() -> None:
    # Needs btree_gist (uuid equality in a GiST index). Only a local throwaway database built
    # without contrib modules may skip it, as in 0001; services still archive the previous
    # list under a project row lock, so the constraint is a second line of defence.
    if not _has_btree_gist() and os.environ.get("MIGRATIONS_SKIP_MISSING_EXTENSIONS") == "1":
        print("WARNING: btree_gist missing; price list overlap constraint skipped")  # noqa: T201
        return
    op.execute(PRICE_LIST_OVERLAP)


ENUMS = (
    "unit_status",
    "unit_finishing",
    "unit_view",
    "unit_type",
    "price_list_status",
    "building_status",
    "plot_ownership",
    "project_status",
)


def upgrade() -> None:
    op.create_table(
        "land_owners",
        sa.Column("full_name_ar", sa.String(length=200), nullable=False),
        sa.Column("full_name_en", sa.String(length=200), nullable=True),
        sa.Column("phone_e164", sa.String(length=20), nullable=True),
        sa.Column("national_id_enc", sa.String(length=200), nullable=True),
        sa.Column("national_id_last4", sa.String(length=4), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("updated_by_id", sa.UUID(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by_id", sa.UUID(), nullable=True),
        sa.CheckConstraint(
            "(national_id_enc IS NULL) = (national_id_last4 IS NULL)",
            name=op.f("ck_land_owners_national_id_pair"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_land_owners_created_by_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["deleted_by_id"],
            ["users.id"],
            name=op.f("fk_land_owners_deleted_by_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_land_owners_updated_by_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_land_owners")),
    )
    op.create_table(
        "projects",
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("name_ar", sa.String(length=160), nullable=False),
        sa.Column("name_en", sa.String(length=160), nullable=True),
        sa.Column("city", sa.String(length=80), nullable=False),
        sa.Column("district", sa.String(length=120), nullable=True),
        sa.Column("address", sa.String(length=300), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "planning", "under_construction", "delivering", "delivered", name="project_status"
            ),
            server_default="planning",
            nullable=False,
        ),
        sa.Column("launch_date", sa.Date(), nullable=True),
        sa.Column("expected_delivery_date", sa.Date(), nullable=True),
        sa.Column("lat", sa.Numeric(precision=9, scale=6), nullable=True),
        sa.Column("lng", sa.Numeric(precision=9, scale=6), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("updated_by_id", sa.UUID(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by_id", sa.UUID(), nullable=True),
        sa.CheckConstraint(
            "expected_delivery_date IS NULL OR launch_date IS NULL OR expected_delivery_date >= launch_date",
            name=op.f("ck_projects_delivery_after_launch"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_projects_created_by_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["deleted_by_id"],
            ["users.id"],
            name=op.f("fk_projects_deleted_by_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_projects_updated_by_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_projects")),
    )
    op.create_index(
        "uq_projects_code",
        "projects",
        [sa.literal_column("lower(code)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_table(
        "plots",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("plot_number", sa.String(length=40), nullable=True),
        sa.Column("area_m2", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column(
            "ownership",
            sa.Enum("owned", "partnership", name="plot_ownership"),
            server_default="owned",
            nullable=False,
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("updated_by_id", sa.UUID(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by_id", sa.UUID(), nullable=True),
        sa.CheckConstraint("area_m2 > 0", name=op.f("ck_plots_area_positive")),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_plots_created_by_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["deleted_by_id"],
            ["users.id"],
            name=op.f("fk_plots_deleted_by_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_plots_project_id_projects")
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_plots_updated_by_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plots")),
        sa.UniqueConstraint("id", "project_id", name="uq_plots_id_project"),
    )
    op.create_index(op.f("ix_plots_project_id"), "plots", ["project_id"], unique=False)
    op.create_index(
        "uq_plots_project_code",
        "plots",
        ["project_id", sa.literal_column("lower(code)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_table(
        "buildings",
        sa.Column("plot_id", sa.UUID(), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("name_ar", sa.String(length=120), nullable=True),
        sa.Column("name_en", sa.String(length=120), nullable=True),
        sa.Column("floors_above", sa.SmallInteger(), nullable=False),
        sa.Column("floors_below", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("has_roof", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "planned",
                "excavation",
                "structure",
                "finishing",
                "delivered",
                name="building_status",
            ),
            server_default="planned",
            nullable=False,
        ),
        sa.Column("delivery_date", sa.Date(), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("updated_by_id", sa.UUID(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by_id", sa.UUID(), nullable=True),
        sa.CheckConstraint(
            "floors_above BETWEEN 0 AND 60", name=op.f("ck_buildings_floors_above_range")
        ),
        sa.CheckConstraint(
            "floors_below BETWEEN 0 AND 5", name=op.f("ck_buildings_floors_below_range")
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_buildings_created_by_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["deleted_by_id"],
            ["users.id"],
            name=op.f("fk_buildings_deleted_by_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["plot_id", "project_id"],
            ["plots.id", "plots.project_id"],
            name="fk_buildings_plot_project",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_buildings_project_id_projects")
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_buildings_updated_by_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_buildings")),
        sa.UniqueConstraint("id", "project_id", name="uq_buildings_id_project"),
    )
    op.create_index(op.f("ix_buildings_plot_id"), "buildings", ["plot_id"], unique=False)
    op.create_index(op.f("ix_buildings_project_id"), "buildings", ["project_id"], unique=False)
    op.create_index(
        "uq_buildings_project_code",
        "buildings",
        ["project_id", sa.literal_column("lower(code)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_table(
        "plot_partnerships",
        sa.Column("plot_id", sa.UUID(), nullable=False),
        sa.Column("land_owner_id", sa.UUID(), nullable=False),
        sa.Column("owner_share_pct", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("agreement_date", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("updated_by_id", sa.UUID(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by_id", sa.UUID(), nullable=True),
        sa.CheckConstraint(
            "owner_share_pct > 0 AND owner_share_pct <= 100",
            name=op.f("ck_plot_partnerships_share_pct_range"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_plot_partnerships_created_by_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["deleted_by_id"],
            ["users.id"],
            name=op.f("fk_plot_partnerships_deleted_by_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["land_owner_id"],
            ["land_owners.id"],
            name=op.f("fk_plot_partnerships_land_owner_id_land_owners"),
        ),
        sa.ForeignKeyConstraint(
            ["plot_id"], ["plots.id"], name=op.f("fk_plot_partnerships_plot_id_plots")
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_plot_partnerships_updated_by_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plot_partnerships")),
    )
    op.create_index(
        op.f("ix_plot_partnerships_land_owner_id"),
        "plot_partnerships",
        ["land_owner_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_plot_partnerships_plot_id"), "plot_partnerships", ["plot_id"], unique=False
    )
    op.create_index(
        "uq_plot_partnerships_plot_owner",
        "plot_partnerships",
        ["plot_id", "land_owner_id"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_table(
        "price_lists",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column(
            "status",
            sa.Enum("draft", "active", "archived", name="price_list_status"),
            server_default="draft",
            nullable=False,
        ),
        sa.Column("effective_from", sa.Date(), nullable=True),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("rules", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("approved_by_id", sa.UUID(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("updated_by_id", sa.UUID(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by_id", sa.UUID(), nullable=True),
        sa.CheckConstraint(
            "status = 'draft' OR effective_from IS NOT NULL",
            name=op.f("ck_price_lists_effective_from_when_live"),
        ),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_from IS NULL OR effective_to >= effective_from",
            name=op.f("ck_price_lists_effective_range"),
        ),
        sa.ForeignKeyConstraint(
            ["approved_by_id"], ["users.id"], name=op.f("fk_price_lists_approved_by_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_price_lists_created_by_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["deleted_by_id"],
            ["users.id"],
            name=op.f("fk_price_lists_deleted_by_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_price_lists_project_id_projects")
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_price_lists_updated_by_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_price_lists")),
        sa.UniqueConstraint("project_id", "number", name="uq_price_lists_project_number"),
    )
    op.create_index(op.f("ix_price_lists_project_id"), "price_lists", ["project_id"], unique=False)
    _add_price_list_overlap_constraint()
    op.create_table(
        "floors",
        sa.Column("building_id", sa.UUID(), nullable=False),
        sa.Column("level", sa.SmallInteger(), nullable=False),
        sa.Column("is_roof", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("label_ar", sa.String(length=60), nullable=False),
        sa.Column("label_en", sa.String(length=60), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("updated_by_id", sa.UUID(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by_id", sa.UUID(), nullable=True),
        sa.CheckConstraint("level BETWEEN -5 AND 61", name=op.f("ck_floors_level_range")),
        sa.ForeignKeyConstraint(
            ["building_id"], ["buildings.id"], name=op.f("fk_floors_building_id_buildings")
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_floors_created_by_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["deleted_by_id"],
            ["users.id"],
            name=op.f("fk_floors_deleted_by_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_floors_updated_by_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_floors")),
        sa.UniqueConstraint("id", "building_id", name="uq_floors_id_building"),
    )
    op.create_index(op.f("ix_floors_building_id"), "floors", ["building_id"], unique=False)
    op.create_index(
        "uq_floors_building_level",
        "floors",
        ["building_id", "level"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_table(
        "units",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("building_id", sa.UUID(), nullable=False),
        sa.Column("floor_id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=30), nullable=False),
        sa.Column(
            "unit_type",
            sa.Enum("apartment", "duplex", "penthouse", "roof", "commercial", name="unit_type"),
            nullable=False,
        ),
        sa.Column("floors_span", sa.SmallInteger(), server_default="1", nullable=False),
        sa.Column("area_m2", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("net_area_m2", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column(
            "outdoor_area_m2", sa.Numeric(precision=10, scale=2), server_default="0", nullable=False
        ),
        sa.Column("bedrooms", sa.SmallInteger(), nullable=True),
        sa.Column("bathrooms", sa.SmallInteger(), nullable=True),
        sa.Column(
            "view",
            sa.Enum("street", "garden", "corner", "back", "main_road", "other", name="unit_view"),
            nullable=True,
        ),
        sa.Column(
            "finishing",
            sa.Enum(
                "core_shell", "semi_finished", "fully_finished", "super_lux", name="unit_finishing"
            ),
            server_default="semi_finished",
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "available",
                "on_hold",
                "reserved",
                "contracted",
                "sold",
                "delivered",
                "owner_share",
                name="unit_status",
            ),
            server_default="available",
            nullable=False,
        ),
        sa.Column("land_owner_id", sa.UUID(), nullable=True),
        sa.Column("price_per_m2", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("total_price", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("price_list_id", sa.UUID(), nullable=True),
        sa.Column("handed_over_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("updated_by_id", sa.UUID(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by_id", sa.UUID(), nullable=True),
        sa.CheckConstraint(
            "(status = 'owner_share') = (land_owner_id IS NOT NULL)",
            name=op.f("ck_units_owner_share_owner"),
        ),
        sa.CheckConstraint(
            "(price_per_m2 IS NULL) = (total_price IS NULL)", name=op.f("ck_units_price_pair")
        ),
        sa.CheckConstraint("area_m2 > 0", name=op.f("ck_units_area_positive")),
        sa.CheckConstraint("floors_span BETWEEN 1 AND 3", name=op.f("ck_units_floors_span_range")),
        sa.CheckConstraint(
            "net_area_m2 IS NULL OR (net_area_m2 > 0 AND net_area_m2 <= area_m2)",
            name=op.f("ck_units_net_area_range"),
        ),
        sa.CheckConstraint("outdoor_area_m2 >= 0", name=op.f("ck_units_outdoor_area_nonnegative")),
        sa.CheckConstraint(
            "total_price IS NULL OR total_price > 0", name=op.f("ck_units_price_positive")
        ),
        sa.ForeignKeyConstraint(
            ["building_id", "project_id"],
            ["buildings.id", "buildings.project_id"],
            name="fk_units_building_project",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_units_created_by_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["deleted_by_id"],
            ["users.id"],
            name=op.f("fk_units_deleted_by_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["floor_id", "building_id"],
            ["floors.id", "floors.building_id"],
            name="fk_units_floor_building",
        ),
        sa.ForeignKeyConstraint(
            ["land_owner_id"], ["land_owners.id"], name=op.f("fk_units_land_owner_id_land_owners")
        ),
        sa.ForeignKeyConstraint(
            ["price_list_id"],
            ["price_lists.id"],
            name=op.f("fk_units_price_list_id_price_lists"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_units_project_id_projects")
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_units_updated_by_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_units")),
    )
    op.create_index("ix_units_building_id", "units", ["building_id"], unique=False)
    op.create_index("ix_units_floor_id", "units", ["floor_id"], unique=False)
    op.create_index(op.f("ix_units_land_owner_id"), "units", ["land_owner_id"], unique=False)
    op.create_index("ix_units_project_status", "units", ["project_id", "status"], unique=False)
    op.create_index(
        "uq_units_project_code",
        "units",
        ["project_id", sa.literal_column("lower(code)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.execute(UNITS_STATUS_GUARD)
    op.create_table(
        "price_list_items",
        sa.Column("price_list_id", sa.UUID(), nullable=False),
        sa.Column("unit_id", sa.UUID(), nullable=False),
        sa.Column("price_per_m2", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("total_price", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("is_manual", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "price_per_m2 > 0 AND total_price > 0", name=op.f("ck_price_list_items_prices_positive")
        ),
        sa.ForeignKeyConstraint(
            ["price_list_id"],
            ["price_lists.id"],
            name=op.f("fk_price_list_items_price_list_id_price_lists"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["unit_id"], ["units.id"], name=op.f("fk_price_list_items_unit_id_units")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_price_list_items")),
        sa.UniqueConstraint("price_list_id", "unit_id", name="uq_price_list_items_list_unit"),
    )
    op.create_index(
        op.f("ix_price_list_items_unit_id"), "price_list_items", ["unit_id"], unique=False
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_units_status_guard ON units")
    op.execute("DROP FUNCTION IF EXISTS units_status_guard()")
    op.execute("DROP FUNCTION IF EXISTS units_expected_status(units)")
    op.drop_index(op.f("ix_price_list_items_unit_id"), table_name="price_list_items")
    op.drop_table("price_list_items")
    op.drop_index(
        "uq_units_project_code", table_name="units", postgresql_where=sa.text("deleted_at IS NULL")
    )
    op.drop_index("ix_units_project_status", table_name="units")
    op.drop_index(op.f("ix_units_land_owner_id"), table_name="units")
    op.drop_index("ix_units_floor_id", table_name="units")
    op.drop_index("ix_units_building_id", table_name="units")
    op.drop_table("units")
    op.drop_index(
        "uq_floors_building_level",
        table_name="floors",
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.drop_index(op.f("ix_floors_building_id"), table_name="floors")
    op.drop_table("floors")
    op.drop_index(op.f("ix_price_lists_project_id"), table_name="price_lists")
    op.drop_table("price_lists")
    op.drop_index(
        "uq_plot_partnerships_plot_owner",
        table_name="plot_partnerships",
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.drop_index(op.f("ix_plot_partnerships_plot_id"), table_name="plot_partnerships")
    op.drop_index(op.f("ix_plot_partnerships_land_owner_id"), table_name="plot_partnerships")
    op.drop_table("plot_partnerships")
    op.drop_index(
        "uq_buildings_project_code",
        table_name="buildings",
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.drop_index(op.f("ix_buildings_project_id"), table_name="buildings")
    op.drop_index(op.f("ix_buildings_plot_id"), table_name="buildings")
    op.drop_table("buildings")
    op.drop_index(
        "uq_plots_project_code", table_name="plots", postgresql_where=sa.text("deleted_at IS NULL")
    )
    op.drop_index(op.f("ix_plots_project_id"), table_name="plots")
    op.drop_table("plots")
    op.drop_index(
        "uq_projects_code", table_name="projects", postgresql_where=sa.text("deleted_at IS NULL")
    )
    op.drop_table("projects")
    op.drop_table("land_owners")
    for name in ENUMS:
        op.execute(f"DROP TYPE IF EXISTS {name}")
