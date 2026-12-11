"""add structured consistency analysis tables

Revision ID: 20261002_0004
Revises: 20261002_0003
Create Date: 2026-10-02
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261002_0004"
down_revision: str | None = "20261002_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "analysis_runs",
        sa.Column("consistency_count", sa.Integer(), nullable=False, server_default="0"),
    )

    op.create_table(
        "consistency_findings",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("analysis_run_id", sa.String(length=36), sa.ForeignKey("analysis_runs.id"), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("claim_a", sa.Text(), nullable=False),
        sa.Column("claim_b", sa.Text(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_consistency_findings_analysis_run_id", "consistency_findings", ["analysis_run_id"])

    op.create_table(
        "consistency_finding_citations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "consistency_finding_id",
            sa.String(length=36),
            sa.ForeignKey("consistency_findings.id"),
            nullable=False,
        ),
        sa.Column("citation_role", sa.String(length=16), nullable=False),
        sa.Column("segment_id", sa.String(length=36), sa.ForeignKey("extracted_segments.id"), nullable=False),
        sa.Column("document_id", sa.String(length=36), sa.ForeignKey("documents.id"), nullable=False),
        sa.Column(
            "document_version_id",
            sa.String(length=36),
            sa.ForeignKey("document_versions.id"),
            nullable=False,
        ),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("section", sa.String(length=255), nullable=True),
        sa.Column("source_start", sa.Integer(), nullable=False),
        sa.Column("source_end", sa.Integer(), nullable=False),
        sa.Column("source_excerpt", sa.Text(), nullable=False),
    )
    op.create_index(
        "ix_consistency_finding_citations_consistency_finding_id",
        "consistency_finding_citations",
        ["consistency_finding_id"],
    )
    op.create_index("ix_consistency_finding_citations_segment_id", "consistency_finding_citations", ["segment_id"])
    op.create_index("ix_consistency_finding_citations_document_id", "consistency_finding_citations", ["document_id"])
    op.create_index(
        "ix_consistency_finding_citations_document_version_id",
        "consistency_finding_citations",
        ["document_version_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_consistency_finding_citations_document_version_id", table_name="consistency_finding_citations")
    op.drop_index("ix_consistency_finding_citations_document_id", table_name="consistency_finding_citations")
    op.drop_index("ix_consistency_finding_citations_segment_id", table_name="consistency_finding_citations")
    op.drop_index(
        "ix_consistency_finding_citations_consistency_finding_id",
        table_name="consistency_finding_citations",
    )
    op.drop_table("consistency_finding_citations")
    op.drop_index("ix_consistency_findings_analysis_run_id", table_name="consistency_findings")
    op.drop_table("consistency_findings")
    op.drop_column("analysis_runs", "consistency_count")
