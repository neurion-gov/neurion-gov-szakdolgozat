"""add structured gap analysis tables

Revision ID: 20261002_0003
Revises: 20260925_0002
Create Date: 2026-10-02
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261002_0003"
down_revision: str | None = "20260925_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "analysis_runs",
        sa.Column("gap_count", sa.Integer(), nullable=False, server_default="0"),
    )

    op.create_table(
        "gap_findings",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("analysis_run_id", sa.String(length=36), sa.ForeignKey("analysis_runs.id"), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("evidence_type", sa.String(length=32), nullable=False),
        sa.Column("related_fact_ids", sa.JSON(), nullable=False),
        sa.Column("absence_basis", sa.JSON(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_gap_findings_analysis_run_id", "gap_findings", ["analysis_run_id"])

    op.create_table(
        "gap_finding_citations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("gap_finding_id", sa.String(length=36), sa.ForeignKey("gap_findings.id"), nullable=False),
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
    op.create_index("ix_gap_finding_citations_gap_finding_id", "gap_finding_citations", ["gap_finding_id"])
    op.create_index("ix_gap_finding_citations_segment_id", "gap_finding_citations", ["segment_id"])
    op.create_index("ix_gap_finding_citations_document_id", "gap_finding_citations", ["document_id"])
    op.create_index(
        "ix_gap_finding_citations_document_version_id",
        "gap_finding_citations",
        ["document_version_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_gap_finding_citations_document_version_id", table_name="gap_finding_citations")
    op.drop_index("ix_gap_finding_citations_document_id", table_name="gap_finding_citations")
    op.drop_index("ix_gap_finding_citations_segment_id", table_name="gap_finding_citations")
    op.drop_index("ix_gap_finding_citations_gap_finding_id", table_name="gap_finding_citations")
    op.drop_table("gap_finding_citations")
    op.drop_index("ix_gap_findings_analysis_run_id", table_name="gap_findings")
    op.drop_table("gap_findings")
    op.drop_column("analysis_runs", "gap_count")
