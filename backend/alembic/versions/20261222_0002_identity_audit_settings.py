"""Identity, audit log and settings.

- ar_normalize(text): Arabic search normalisation (mirrors app/core/arabic.py)
- teams, users (role enum, lower-case unique email, optimistic version)
- refresh_tokens (rotation families)
- audit_logs (append-only: trigger rejects UPDATE/DELETE)
- system_settings (typed key/value, keys declared in code)

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ROLES = (
    "admin",
    "sales_director",
    "sales_manager",
    "sales_agent",
    "broker",
    "finance",
    "viewer",
)

# Must stay byte-for-byte equivalent to app.core.arabic.ar_normalize (tested).
AR_NORMALIZE = r"""
CREATE OR REPLACE FUNCTION ar_normalize(input text) RETURNS text
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
  SELECT lower(
    translate(
      regexp_replace(input, '[ً-ٰٟـ]', '', 'g'),
      'أإآٱىةؤئ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹',
      'اااايهوي01234567890123456789'
    )
  )
$$;
"""

AUDIT_APPEND_ONLY = """
CREATE OR REPLACE FUNCTION audit_logs_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'audit_logs is append-only (% rejected)', TG_OP
    USING ERRCODE = 'insufficient_privilege';
END
$$;
CREATE TRIGGER trg_audit_logs_append_only
  BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_logs
  FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_append_only();
"""


def _uuid_pk() -> sa.Column[sa.Uuid]:
    return sa.Column(
        "id", pg.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
    )


def _entity_columns() -> list[sa.Column[object]]:
    tz = sa.DateTime(timezone=True)
    uid = pg.UUID(as_uuid=True)
    return [
        sa.Column("created_at", tz, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", tz, server_default=sa.func.now(), nullable=False),
        sa.Column("created_by_id", uid, nullable=True),
        sa.Column("updated_by_id", uid, nullable=True),
        sa.Column("deleted_at", tz, nullable=True),
        sa.Column("deleted_by_id", uid, nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
    ]


def _actor_fks(table: str) -> None:
    for col in ("created_by_id", "updated_by_id", "deleted_by_id"):
        op.create_foreign_key(f"fk_{table}_{col}_users", table, "users", [col], ["id"])


def upgrade() -> None:
    op.execute(AR_NORMALIZE)

    user_role = pg.ENUM(*ROLES, name="user_role", create_type=False)
    user_role.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "teams",
        _uuid_pk(),
        sa.Column("name_ar", sa.String(120), nullable=False),
        sa.Column("name_en", sa.String(120)),
        sa.Column("manager_id", pg.UUID(as_uuid=True)),
        sa.Column("director_id", pg.UUID(as_uuid=True)),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        *_entity_columns(),
    )
    op.create_index(
        "uq_teams_name_ar",
        "teams",
        [sa.text("lower(name_ar)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    op.create_table(
        "users",
        _uuid_pk(),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("phone_e164", sa.String(20)),
        sa.Column("full_name_ar", sa.String(200), nullable=False),
        sa.Column("full_name_en", sa.String(200)),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", user_role, nullable=False),
        sa.Column(
            "team_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("teams.id", name="fk_users_team_id"),
        ),
        sa.Column("accepts_leads", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("locale", sa.String(2), server_default="ar", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "must_change_password", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("password_changed_at", sa.DateTime(timezone=True)),
        sa.Column("last_login_at", sa.DateTime(timezone=True)),
        *_entity_columns(),
        sa.CheckConstraint("email = lower(email)", name="ck_users_email_lowercase"),
        sa.CheckConstraint("locale IN ('ar', 'en')", name="ck_users_locale_valid"),
    )
    op.create_index(
        "uq_users_email",
        "users",
        ["email"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index("ix_users_team_id", "users", ["team_id"])
    op.create_index("ix_users_role", "users", ["role"])

    op.create_foreign_key("fk_teams_manager_id", "teams", "users", ["manager_id"], ["id"])
    op.create_foreign_key("fk_teams_director_id", "teams", "users", ["director_id"], ["id"])
    _actor_fks("teams")
    _actor_fks("users")

    op.create_table(
        "refresh_tokens",
        _uuid_pk(),
        sa.Column(
            "user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey(
                "users.id", ondelete="CASCADE", name="fk_refresh_tokens_user_id_users"
            ),
            nullable=False,
        ),
        sa.Column("family_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_reason", sa.String(32)),
        sa.Column("replaced_by_id", pg.UUID(as_uuid=True)),
        sa.Column("ip", sa.String(64)),
        sa.Column("user_agent", sa.String(512)),
        sa.UniqueConstraint("token_hash", name="uq_refresh_tokens_token_hash"),
    )
    op.create_index("ix_refresh_tokens_user_id", "refresh_tokens", ["user_id"])
    op.create_index("ix_refresh_tokens_family_id", "refresh_tokens", ["family_id"])

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("actor_user_id", pg.UUID(as_uuid=True)),
        sa.Column("actor_role", sa.String(32)),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("entity_type", sa.String(64), nullable=False),
        sa.Column("entity_id", pg.UUID(as_uuid=True)),
        sa.Column("before", pg.JSONB()),
        sa.Column("after", pg.JSONB()),
        sa.Column("changed_fields", pg.ARRAY(sa.String(64))),
        sa.Column("reason", sa.Text()),
        sa.Column("request_id", sa.String(64)),
        sa.Column("ip", sa.String(64)),
        sa.Column("user_agent", sa.String(512)),
    )
    op.create_index(
        "ix_audit_logs_entity", "audit_logs", ["entity_type", "entity_id", "occurred_at"]
    )
    op.create_index("ix_audit_logs_actor", "audit_logs", ["actor_user_id", "occurred_at"])
    op.create_index("ix_audit_logs_occurred_at", "audit_logs", ["occurred_at"])
    op.execute(AUDIT_APPEND_ONLY)

    op.create_table(
        "system_settings",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", pg.JSONB(), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_by_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", name="fk_system_settings_updated_by_id_users"),
        ),
    )


def downgrade() -> None:
    op.drop_table("system_settings")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_append_only ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS audit_logs_append_only()")
    op.drop_table("audit_logs")
    op.drop_table("refresh_tokens")
    op.drop_constraint("fk_teams_manager_id", "teams", type_="foreignkey")
    op.drop_constraint("fk_teams_director_id", "teams", type_="foreignkey")
    for table in ("teams", "users"):
        for col in ("created_by_id", "updated_by_id", "deleted_by_id"):
            op.drop_constraint(f"fk_{table}_{col}_users", table, type_="foreignkey")
    op.drop_table("users")
    op.drop_table("teams")
    pg.ENUM(name="user_role").drop(op.get_bind(), checkfirst=True)
    op.execute("DROP FUNCTION IF EXISTS ar_normalize(text)")
