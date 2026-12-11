"""store analysis run reproducibility metadata

Revision ID: 20261002_0006
Revises: 20261002_0005
Create Date: 2026-10-02
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261002_0006"
down_revision: str | None = "20261002_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "analysis_runs",
        sa.Column("output_schema_version", sa.String(length=96), nullable=False, server_default="unknown"),
    )
    op.add_column("analysis_runs", sa.Column("settings_snapshot", sa.JSON(), nullable=True))
    op.execute(
        """
        UPDATE analysis_runs
        SET output_schema_version = CASE prompt_version
            WHEN 'fact_extraction_v1' THEN 'fact_extraction_output_v1'
            WHEN 'gap_analysis_v1' THEN 'gap_analysis_output_v1'
            WHEN 'consistency_analysis_v1' THEN 'consistency_analysis_output_v1'
            ELSE 'unknown'
        END
        """
    )


def downgrade() -> None:
    op.drop_column("analysis_runs", "settings_snapshot")
    op.drop_column("analysis_runs", "output_schema_version")
