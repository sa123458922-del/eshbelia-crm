"""Enable PostgreSQL extensions used across the schema.

- pg_trgm:    fuzzy / partial matching for Arabic names and phone suffixes (phase 3)
- btree_gist: exclusion constraints (non-overlapping price lists / commission rules, phase 2+)

UUIDs use the built-in gen_random_uuid() (PostgreSQL 13+), so pgcrypto is not needed.
Emails are stored lower-cased with a unique index, so citext is not needed either.

Set MIGRATIONS_SKIP_MISSING_EXTENSIONS=1 only for local throwaway databases whose
PostgreSQL build lacks contrib modules; CI and Docker never set it.

Revision ID: 0001
Revises:
Create Date: 2026-12-22
"""

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EXTENSIONS = ("pg_trgm", "btree_gist")


def _available(name: str) -> bool:
    row = (
        op.get_bind()
        .execute(sa.text("SELECT 1 FROM pg_available_extensions WHERE name = :n"), {"n": name})
        .first()
    )
    return row is not None


def upgrade() -> None:
    skip_missing = os.environ.get("MIGRATIONS_SKIP_MISSING_EXTENSIONS") == "1"
    for ext in EXTENSIONS:
        if skip_missing and not _available(ext):
            print(f"WARNING: extension {ext} not available; skipped (local mode)")  # noqa: T201
            continue
        op.execute(f'CREATE EXTENSION IF NOT EXISTS "{ext}"')


def downgrade() -> None:
    for ext in reversed(EXTENSIONS):
        op.execute(f'DROP EXTENSION IF EXISTS "{ext}"')
