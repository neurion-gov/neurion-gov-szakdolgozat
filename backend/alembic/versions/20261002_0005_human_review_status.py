"""separate technical run status and human review decisions

Revision ID: 20261002_0005
Revises: 20261002_0004
Create Date: 2026-10-02
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261002_0005"
down_revision: str | None = "20261002_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE analysis_runs
        SET status = CASE status
            WHEN 'pending' THEN 'PENDING'
            WHEN 'running' THEN 'RUNNING'
            WHEN 'completed' THEN 'SUCCEEDED'
            WHEN 'failed' THEN 'FAILED'
            ELSE status
        END
        """
    )
    op.execute(
        """
        UPDATE ai_calls
        SET status = CASE status
            WHEN 'pending' THEN 'PENDING'
            WHEN 'running' THEN 'RUNNING'
            WHEN 'success' THEN 'SUCCEEDED'
            WHEN 'failure' THEN 'FAILED'
            WHEN 'failed' THEN 'FAILED'
            ELSE status
        END
        """
    )

    op.create_table(
        "human_reviews",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("analysis_run_id", sa.String(length=36), sa.ForeignKey("analysis_runs.id"), nullable=False),
        sa.Column("target_type", sa.String(length=64), nullable=False),
        sa.Column("target_id", sa.String(length=36), nullable=False),
        sa.Column("review_status", sa.String(length=32), nullable=False),
        sa.Column("reviewer_id", sa.String(length=128), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("edited_payload", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_human_reviews_analysis_run_id", "human_reviews", ["analysis_run_id"])
    op.create_index("ix_human_reviews_target_type", "human_reviews", ["target_type"])
    op.create_index("ix_human_reviews_target_id", "human_reviews", ["target_id"])


def downgrade() -> None:
    op.drop_index("ix_human_reviews_target_id", table_name="human_reviews")
    op.drop_index("ix_human_reviews_target_type", table_name="human_reviews")
    op.drop_index("ix_human_reviews_analysis_run_id", table_name="human_reviews")
    op.drop_table("human_reviews")

    op.execute(
        """
        UPDATE ai_calls
        SET status = CASE status
            WHEN 'PENDING' THEN 'pending'
            WHEN 'RUNNING' THEN 'running'
            WHEN 'SUCCEEDED' THEN 'success'
            WHEN 'FAILED' THEN 'failure'
            ELSE status
        END
        """
    )
    op.execute(
        """
        UPDATE analysis_runs
        SET status = CASE status
            WHEN 'PENDING' THEN 'pending'
            WHEN 'RUNNING' THEN 'running'
            WHEN 'SUCCEEDED' THEN 'completed'
            WHEN 'FAILED' THEN 'failed'
            ELSE status
        END
        """
    )
