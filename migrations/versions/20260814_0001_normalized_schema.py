"""Create the normalized modular-monolith schema.

Revision ID: 20260814_0001
Revises:
Create Date: 2026-08-14
"""
from __future__ import annotations

from alembic import op

from app.db.base import Base
import app.db.models  # noqa: F401 - registers mapped tables


revision = "20260814_0001"
down_revision = None
branch_labels = None
depends_on = None


# Keep the baseline bounded: tables introduced by later revisions must not be
# silently pulled into this migration when the ORM metadata grows.
BASELINE_TABLES = frozenset(
    {
        "artifacts",
        "assignment_series",
        "assignment_submissions",
        "assignments",
        "auth_sessions",
        "character_profiles",
        "child_profiles",
        "child_progress",
        "conversations",
        "domain_events",
        "family_rules",
        "file_objects",
        "goal_steps",
        "goals",
        "households",
        "idempotency_commands",
        "ledger_entries",
        "message_receipts",
        "messages",
        "notifications",
        "outbox_events",
        "owned_artifacts",
        "parent_accounts",
        "rule_violations",
        "skill_configs",
        "store_items",
        "store_orders",
    }
)


def upgrade() -> None:
    bind = op.get_bind()
    for table in Base.metadata.sorted_tables:
        if table.name in BASELINE_TABLES:
            table.create(bind=bind, checkfirst=True)


def downgrade() -> None:
    bind = op.get_bind()
    for table in reversed(Base.metadata.sorted_tables):
        if table.name in BASELINE_TABLES:
            table.drop(bind=bind, checkfirst=True)
