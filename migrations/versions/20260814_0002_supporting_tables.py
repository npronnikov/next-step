"""Add supporting identity, template, equipment and achievement tables.

Revision ID: 20260814_0002
Revises: 20260814_0001
Create Date: 2026-08-14
"""
from __future__ import annotations

from alembic import op

from app.db.models import Achievement, AssignmentTemplate, EquippedArtifact, PasswordToken


revision = "20260814_0002"
down_revision = "20260814_0001"
branch_labels = None
depends_on = None

TABLES = [PasswordToken.__table__, AssignmentTemplate.__table__, EquippedArtifact.__table__, Achievement.__table__]


def upgrade() -> None:
    bind = op.get_bind()
    for table in TABLES:
        table.create(bind=bind, checkfirst=True)


def downgrade() -> None:
    bind = op.get_bind()
    for table in reversed(TABLES):
        table.drop(bind=bind, checkfirst=True)
