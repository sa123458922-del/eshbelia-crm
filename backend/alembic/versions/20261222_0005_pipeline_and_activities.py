"""Pipeline and activities (Phase 4).

- ``lost_reasons`` with the default reasons; leads must carry one when lost (existing lost
  leads get "other").
- ``lead_stage_history`` (append-only), back-filled from each lead's creation and current
  stage.
- ``site_visits`` with reminder bookkeeping; one scheduled visit per lead.
- ``activities``: Phase 3 kept web inquiries in ``leads.source_meta.inquiries``; they move
  here as ``inquiry`` activities (and back on downgrade).
- ``leads.position`` is dropped: the board orders cards by score, activity or age instead
  of a manual order nobody maintained.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-22 13:24:26.366524+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ENUMS = ("visit_status", "activity_type", "activity_direction", "call_outcome", "activity_priority")
ACTOR_TABLES = ("lost_reasons", "site_visits", "activities")
ACTOR_COLUMNS = ("created_by_id", "updated_by_id", "deleted_by_id")
LEAD_STAGE = postgresql.ENUM(name="lead_stage", create_type=False)

# (code, Arabic, English, is_system, order)
LOST_REASONS = (
    ("price_too_high", "السعر أعلى من ميزانيته", "Price above budget", False, 10),
    ("payment_terms", "نظام السداد غير مناسب", "Payment plan doesn't suit", False, 20),
    ("location", "الموقع غير مناسب", "Location doesn't suit", False, 30),
    ("unit_unavailable", "الوحدة المطلوبة غير متاحة", "Wanted unit not available", False, 40),
    ("bought_elsewhere", "اشترى من مطور آخر", "Bought from another developer", False, 50),
    ("postponed", "أجّل قرار الشراء", "Postponed buying", False, 60),
    ("no_response", "لا يرد على التواصل", "Not responding", False, 70),
    ("not_serious", "غير جاد", "Not a serious buyer", False, 80),
    ("other", "سبب آخر", "Other", False, 900),
    ("contract_cancelled", "إلغاء التعاقد", "Contract cancelled", True, 1000),
)


def _add_actor_fks() -> None:
    for table in ACTOR_TABLES:
        for column in ACTOR_COLUMNS:
            op.create_foreign_key(
                op.f(f"fk_{table}_{column}_users"), table, "users", [column], ["id"]
            )


def _seed_lost_reasons() -> None:
    table = sa.table(
        "lost_reasons",
        sa.column("code", sa.String),
        sa.column("name_ar", sa.String),
        sa.column("name_en", sa.String),
        sa.column("is_system", sa.Boolean),
        sa.column("sort_order", sa.SmallInteger),
    )
    op.bulk_insert(
        table,
        [
            {"code": c, "name_ar": ar, "name_en": en, "is_system": system, "sort_order": order}
            for c, ar, en, system, order in LOST_REASONS
        ],
    )


def _backfill() -> None:
    op.execute(
        "UPDATE leads SET lost_reason_id = (SELECT id FROM lost_reasons WHERE code = 'other') "
        "WHERE stage = 'lost' AND lost_reason_id IS NULL"
    )
    op.create_check_constraint(
        op.f("ck_leads_lost_has_reason"), "leads", "stage <> 'lost' OR lost_reason_id IS NOT NULL"
    )
    op.execute(
        "INSERT INTO lead_stage_history (lead_id, from_stage, to_stage, changed_by_id, changed_at) "
        "SELECT id, NULL, 'new', created_by_id, created_at FROM leads"
    )
    op.execute(
        "INSERT INTO lead_stage_history (lead_id, from_stage, to_stage, changed_by_id, changed_at,"
        " seconds_in_prev_stage, lost_reason_id) "
        "SELECT id, 'new', stage, updated_by_id, stage_changed_at,"
        " GREATEST(0, EXTRACT(EPOCH FROM stage_changed_at - created_at))::int, lost_reason_id "
        "FROM leads WHERE stage <> 'new'"
    )
    op.execute(
        """
        INSERT INTO activities (type, direction, body, occurred_at, contact_id, lead_id, meta,
                                created_at, updated_at)
        SELECT 'inquiry', 'inbound', q->>'message', (q->>'at')::timestamptz, l.contact_id, l.id,
               jsonb_strip_nulls(jsonb_build_object(
                   'source', q->'source', 'utm', q->'utm', 'meta', q->'meta',
                   'unknown_project_code', q->'unknown_project_code')),
               (q->>'at')::timestamptz, (q->>'at')::timestamptz
        FROM leads l,
             jsonb_array_elements(COALESCE(l.source_meta->'inquiries', '[]'::jsonb)) AS q
        """
    )
    op.execute("UPDATE leads SET source_meta = source_meta - 'inquiries'")


def _restore_inquiries() -> None:
    op.execute(
        """
        UPDATE leads l SET source_meta = l.source_meta || jsonb_build_object('inquiries', sub.items)
        FROM (
            SELECT lead_id, jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
                       'at', occurred_at, 'source', meta->'source', 'message', body,
                       'utm', meta->'utm', 'meta', meta->'meta',
                       'unknown_project_code', meta->'unknown_project_code'))
                   ORDER BY occurred_at) AS items
            FROM activities
            WHERE type = 'inquiry' AND lead_id IS NOT NULL AND deleted_at IS NULL
            GROUP BY lead_id
        ) AS sub
        WHERE l.id = sub.lead_id
        """
    )


def upgrade() -> None:
    # ### commands auto generated by Alembic - please adjust! ###
    op.create_table(
        "lost_reasons",
        sa.Column("code", sa.String(length=40), nullable=True),
        sa.Column("name_ar", sa.String(length=120), nullable=False),
        sa.Column("name_en", sa.String(length=120), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("is_system", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("sort_order", sa.SmallInteger(), server_default=sa.text("100"), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_lost_reasons_created_by_id_users"),
            use_alter=True,
        ),
        sa.ForeignKeyConstraint(
            ["deleted_by_id"],
            ["users.id"],
            name=op.f("fk_lost_reasons_deleted_by_id_users"),
            use_alter=True,
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_lost_reasons_updated_by_id_users"),
            use_alter=True,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lost_reasons")),
    )
    op.create_index(
        "uq_lost_reasons_code",
        "lost_reasons",
        ["code"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL AND (code IS NOT NULL)"),
    )
    op.create_index(
        "uq_lost_reasons_name_ar",
        "lost_reasons",
        ["name_ar"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_table(
        "lead_stage_history",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("lead_id", sa.UUID(), nullable=False),
        sa.Column("from_stage", LEAD_STAGE, nullable=True),
        sa.Column("to_stage", LEAD_STAGE, nullable=False),
        sa.Column("changed_by_id", sa.UUID(), nullable=True),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("seconds_in_prev_stage", sa.Integer(), nullable=True),
        sa.Column("lost_reason_id", sa.UUID(), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("is_system", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.CheckConstraint(
            "to_stage <> 'lost' OR lost_reason_id IS NOT NULL",
            name=op.f("ck_lead_stage_history_lost_has_reason"),
        ),
        sa.CheckConstraint(
            "from_stage IS NULL OR from_stage <> to_stage",
            name=op.f("ck_lead_stage_history_changes_stage"),
        ),
        sa.ForeignKeyConstraint(
            ["changed_by_id"], ["users.id"], name=op.f("fk_lead_stage_history_changed_by_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["lead_id"], ["leads.id"], name=op.f("fk_lead_stage_history_lead_id_leads")
        ),
        sa.ForeignKeyConstraint(
            ["lost_reason_id"],
            ["lost_reasons.id"],
            name=op.f("fk_lead_stage_history_lost_reason_id_lost_reasons"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lead_stage_history")),
    )
    op.create_index(
        "ix_lead_stage_history_lead", "lead_stage_history", ["lead_id", "changed_at"], unique=False
    )
    op.create_index(
        "ix_lead_stage_history_to", "lead_stage_history", ["to_stage", "changed_at"], unique=False
    )
    op.create_table(
        "site_visits",
        sa.Column("lead_id", sa.UUID(), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("agent_id", sa.UUID(), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_min", sa.SmallInteger(), server_default=sa.text("60"), nullable=False),
        sa.Column(
            "status",
            sa.Enum("scheduled", "completed", "no_show", "cancelled", name="visit_status"),
            server_default="scheduled",
            nullable=False,
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("outcome_notes", sa.Text(), nullable=True),
        sa.Column("cancel_reason", sa.String(length=300), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "reschedule_count", sa.SmallInteger(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("reminder_24h_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reminder_1h_sent_at", sa.DateTime(timezone=True), nullable=True),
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
            "(status = 'scheduled') = (closed_at IS NULL)",
            name=op.f("ck_site_visits_closed_when_not_scheduled"),
        ),
        sa.CheckConstraint(
            "status <> 'cancelled' OR cancel_reason IS NOT NULL",
            name=op.f("ck_site_visits_cancel_has_reason"),
        ),
        sa.CheckConstraint(
            "duration_min BETWEEN 15 AND 480", name=op.f("ck_site_visits_duration_range")
        ),
        sa.ForeignKeyConstraint(
            ["agent_id"], ["users.id"], name=op.f("fk_site_visits_agent_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_site_visits_created_by_id_users"),
            use_alter=True,
        ),
        sa.ForeignKeyConstraint(
            ["deleted_by_id"],
            ["users.id"],
            name=op.f("fk_site_visits_deleted_by_id_users"),
            use_alter=True,
        ),
        sa.ForeignKeyConstraint(
            ["lead_id"], ["leads.id"], name=op.f("fk_site_visits_lead_id_leads")
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_site_visits_project_id_projects")
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_site_visits_updated_by_id_users"),
            use_alter=True,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_site_visits")),
    )
    op.create_index(
        "ix_site_visits_agent_time",
        "site_visits",
        ["agent_id", "scheduled_at"],
        unique=False,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_site_visits_due",
        "site_visits",
        ["scheduled_at"],
        unique=False,
        postgresql_where=sa.text("status = 'scheduled' AND deleted_at IS NULL"),
    )
    op.create_index(op.f("ix_site_visits_lead_id"), "site_visits", ["lead_id"], unique=False)
    op.create_index(op.f("ix_site_visits_project_id"), "site_visits", ["project_id"], unique=False)
    op.create_index(
        "uq_site_visits_lead_scheduled",
        "site_visits",
        ["lead_id"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL AND (status = 'scheduled')"),
    )
    op.create_table(
        "activities",
        sa.Column(
            "type",
            sa.Enum(
                "call",
                "whatsapp",
                "meeting",
                "email",
                "note",
                "task",
                "inquiry",
                name="activity_type",
            ),
            nullable=False,
        ),
        sa.Column(
            "direction", sa.Enum("inbound", "outbound", name="activity_direction"), nullable=True
        ),
        sa.Column("subject", sa.String(length=200), nullable=True),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column(
            "call_outcome",
            sa.Enum(
                "answered", "no_answer", "busy", "switched_off", "wrong_number", name="call_outcome"
            ),
            nullable=True,
        ),
        sa.Column("duration_sec", sa.Integer(), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("contact_id", sa.UUID(), nullable=True),
        sa.Column("lead_id", sa.UUID(), nullable=True),
        sa.Column("unit_id", sa.UUID(), nullable=True),
        sa.Column("assigned_to_id", sa.UUID(), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_by_id", sa.UUID(), nullable=True),
        sa.Column(
            "priority",
            sa.Enum("low", "normal", "high", name="activity_priority"),
            server_default="normal",
            nullable=False,
        ),
        sa.Column(
            "meta",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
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
            "call_outcome IS NULL OR type = 'call'", name=op.f("ck_activities_outcome_only_calls")
        ),
        sa.CheckConstraint(
            "type <> 'task' OR (due_at IS NOT NULL AND assigned_to_id IS NOT NULL)",
            name=op.f("ck_activities_task_has_due_and_owner"),
        ),
        sa.CheckConstraint(
            "type = 'task' OR (due_at IS NULL AND completed_at IS NULL)",
            name=op.f("ck_activities_only_tasks_due"),
        ),
        sa.CheckConstraint(
            "duration_sec IS NULL OR duration_sec >= 0",
            name=op.f("ck_activities_duration_positive"),
        ),
        sa.CheckConstraint(
            "num_nonnulls(contact_id, lead_id, unit_id) >= 1",
            name=op.f("ck_activities_has_subject"),
        ),
        sa.ForeignKeyConstraint(
            ["assigned_to_id"], ["users.id"], name=op.f("fk_activities_assigned_to_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["completed_by_id"], ["users.id"], name=op.f("fk_activities_completed_by_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["contact_id"], ["contacts.id"], name=op.f("fk_activities_contact_id_contacts")
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("fk_activities_created_by_id_users"),
            use_alter=True,
        ),
        sa.ForeignKeyConstraint(
            ["deleted_by_id"],
            ["users.id"],
            name=op.f("fk_activities_deleted_by_id_users"),
            use_alter=True,
        ),
        sa.ForeignKeyConstraint(
            ["lead_id"], ["leads.id"], name=op.f("fk_activities_lead_id_leads")
        ),
        sa.ForeignKeyConstraint(
            ["unit_id"], ["units.id"], name=op.f("fk_activities_unit_id_units")
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_id"],
            ["users.id"],
            name=op.f("fk_activities_updated_by_id_users"),
            use_alter=True,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_activities")),
    )
    op.create_index(
        "ix_activities_contact",
        "activities",
        ["contact_id", "occurred_at"],
        unique=False,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_activities_lead",
        "activities",
        ["lead_id", "occurred_at"],
        unique=False,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_activities_open_tasks",
        "activities",
        ["assigned_to_id", "due_at"],
        unique=False,
        postgresql_where=sa.text("type = 'task' AND completed_at IS NULL AND deleted_at IS NULL"),
    )
    op.create_index(op.f("ix_activities_unit_id"), "activities", ["unit_id"], unique=False)
    op.add_column("leads", sa.Column("lost_reason_id", sa.UUID(), nullable=True))
    op.add_column("leads", sa.Column("lost_notes", sa.String(length=500), nullable=True))
    op.add_column("leads", sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        op.f("fk_leads_lost_reason_id_lost_reasons"),
        "leads",
        "lost_reasons",
        ["lost_reason_id"],
        ["id"],
    )
    op.drop_column("leads", "position")
    # ### end Alembic commands ###
    _add_actor_fks()
    _seed_lost_reasons()
    _backfill()


def downgrade() -> None:
    _restore_inquiries()
    op.drop_constraint(op.f("ck_leads_lost_has_reason"), "leads", type_="check")
    # ### commands auto generated by Alembic - please adjust! ###
    op.add_column(
        "leads",
        sa.Column(
            "position",
            sa.INTEGER(),
            server_default=sa.text("0"),
            autoincrement=False,
            nullable=False,
        ),
    )
    op.drop_constraint(op.f("fk_leads_lost_reason_id_lost_reasons"), "leads", type_="foreignkey")
    op.drop_column("leads", "last_activity_at")
    op.drop_column("leads", "lost_notes")
    op.drop_column("leads", "lost_reason_id")
    op.drop_index(op.f("ix_activities_unit_id"), table_name="activities")
    op.drop_index(
        "ix_activities_open_tasks",
        table_name="activities",
        postgresql_where=sa.text("type = 'task' AND completed_at IS NULL AND deleted_at IS NULL"),
    )
    op.drop_index(
        "ix_activities_lead",
        table_name="activities",
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.drop_index(
        "ix_activities_contact",
        table_name="activities",
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.drop_table("activities")
    op.drop_index(
        "uq_site_visits_lead_scheduled",
        table_name="site_visits",
        postgresql_where=sa.text("deleted_at IS NULL AND (status = 'scheduled')"),
    )
    op.drop_index(op.f("ix_site_visits_project_id"), table_name="site_visits")
    op.drop_index(op.f("ix_site_visits_lead_id"), table_name="site_visits")
    op.drop_index(
        "ix_site_visits_due",
        table_name="site_visits",
        postgresql_where=sa.text("status = 'scheduled' AND deleted_at IS NULL"),
    )
    op.drop_index(
        "ix_site_visits_agent_time",
        table_name="site_visits",
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.drop_table("site_visits")
    op.drop_index("ix_lead_stage_history_to", table_name="lead_stage_history")
    op.drop_index("ix_lead_stage_history_lead", table_name="lead_stage_history")
    op.drop_table("lead_stage_history")
    op.drop_index(
        "uq_lost_reasons_name_ar",
        table_name="lost_reasons",
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.drop_index(
        "uq_lost_reasons_code",
        table_name="lost_reasons",
        postgresql_where=sa.text("deleted_at IS NULL AND (code IS NOT NULL)"),
    )
    op.drop_table("lost_reasons")
    # ### end Alembic commands ###
    for enum in ENUMS:
        op.execute(f"DROP TYPE IF EXISTS {enum}")
