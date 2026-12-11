"""Persist version-pinned lexical package search snapshots, not AI analyses.

Revision ID: 20261108_0010
Revises: 20261108_0009
"""

import sqlalchemy as sa

from alembic import op

revision = "20261108_0010"
down_revision = "20261108_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "case_package_searches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("case_package_id", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
    )
    op.create_index("ix_case_package_searches_case_package_id", "case_package_searches", ["case_package_id"])


def downgrade() -> None:
    op.drop_table("case_package_searches")
