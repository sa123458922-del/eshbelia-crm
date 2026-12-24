"""Notifications (Phase 9): in-app notifications with their email outbox, per-user
preferences, and the "notice sent" stamps of the reminder jobs on holds, reservations,
tasks and installments.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-24 07:42:25.407647+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTORS = {
    "notifications": ("created_by_id", "updated_by_id", "deleted_by_id"),
    "notification_preferences": ("created_by_id", "updated_by_id"),
}
STAMPS = (
    ("unit_holds", "expiry_notice_at"),
    ("reservations", "expiry_notice_at"),
    ("activities", "due_notice_at"),
    ("installments", "due_notice_at"),
)


def _timestamps() -> list[sa.Column[object]]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("updated_by_id", sa.UUID(), nullable=True),
    ]  # fmt: skip


def upgrade() -> None:
    op.create_table(
        "notifications",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=60), nullable=False),
        sa.Column("category", sa.String(length=20), nullable=False),
        sa.Column(
            "params",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("entity_type", sa.String(length=20), nullable=False),
        sa.Column("entity_id", sa.UUID(), nullable=False),
        sa.Column("in_app", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "email_status",
            sa.Enum("none", "pending", "sent", "failed", name="notification_email_status"),
            server_default="none",
            nullable=False,
        ),
        sa.Column("email_attempts", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("email_error", sa.Text(), nullable=True),
        sa.Column("emailed_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by_id", sa.UUID(), nullable=True),
        sa.CheckConstraint(
            "in_app OR email_status <> 'none'", name=op.f("ck_notifications_delivered_somewhere")
        ),
        sa.CheckConstraint(
            "(email_status = 'sent') = (emailed_at IS NOT NULL)",
            name=op.f("ck_notifications_emailed_when_sent"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_notifications_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notifications")),
    )
    op.create_index(
        "ix_notifications_user_unread", "notifications", ["user_id", "created_at"],
        postgresql_where=sa.text("deleted_at IS NULL AND in_app AND read_at IS NULL"),
    )  # fmt: skip
    op.create_index("ix_notifications_user_created", "notifications", ["user_id", "created_at"])
    op.create_index(
        "ix_notifications_email_pending", "notifications", ["created_at"],
        postgresql_where=sa.text("email_status = 'pending'"),
    )  # fmt: skip

    op.create_table(
        "notification_preferences",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=60), nullable=False),
        sa.Column("in_app", sa.Boolean(), nullable=False),
        sa.Column("email", sa.Boolean(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_notification_preferences_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "kind", name=op.f("pk_notification_preferences")),
    )
    for table, columns in ACTORS.items():
        for column in columns:
            op.create_foreign_key(
                op.f(f"fk_{table}_{column}_users"), table, "users", [column], ["id"]
            )
    for table, column in STAMPS:
        op.add_column(table, sa.Column(column, sa.DateTime(timezone=True), nullable=True))
    # Records that already exist were never announced; don't flood the bell with them.
    op.execute(
        "UPDATE unit_holds SET expiry_notice_at = now() WHERE status = 'active' "
        "AND expires_at <= now() + interval '2 hours'"
    )
    op.execute(
        "UPDATE reservations SET expiry_notice_at = now() WHERE status = 'active' "
        "AND expires_at <= now() + interval '2 days'"
    )


def downgrade() -> None:
    for table, column in STAMPS:
        op.drop_column(table, column)
    op.drop_table("notification_preferences")
    op.drop_index("ix_notifications_email_pending", table_name="notifications")
    op.drop_index("ix_notifications_user_created", table_name="notifications")
    op.drop_index("ix_notifications_user_unread", table_name="notifications")
    op.drop_table("notifications")
    sa.Enum(name="notification_email_status").drop(op.get_bind(), checkfirst=False)
