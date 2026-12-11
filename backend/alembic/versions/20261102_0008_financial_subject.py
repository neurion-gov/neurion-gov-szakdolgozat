"""Preserve financial subject upgrades for previously migrated installations.

Revision ID: 20261102_0008
Revises: 20261007_0007
"""

import sqlalchemy as sa

from alembic import context, op

revision = "20261102_0008"
down_revision = "20261007_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # An early review commit added this column directly to revision 0007.
    if not context.is_offline_mode():
        columns = sa.inspect(op.get_bind()).get_columns("financial_items")
        if any(column["name"] == "financial_subject" for column in columns):
            return
    op.add_column("financial_items", sa.Column("financial_subject", sa.String(255), nullable=True))


def downgrade() -> None:
    op.drop_column("financial_items", "financial_subject")
