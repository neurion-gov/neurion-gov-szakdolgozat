"""add ai fact extraction tables

Revision ID: 20260925_0002
Revises: 20260925_0001
Create Date: 2026-09-25
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260925_0002"
down_revision: str | None = "20260925_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "analysis_runs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("document_id", sa.String(length=36), sa.ForeignKey("documents.id"), nullable=False),
        sa.Column(
            "document_version_id",
            sa.String(length=36),
            sa.ForeignKey("document_versions.id"),
            nullable=False,
        ),
        sa.Column("analysis_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("workflow_version", sa.String(length=96), nullable=False),
        sa.Column("prompt_version", sa.String(length=96), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=128), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("fact_count", sa.Integer(), nullable=False),
        sa.Column("valid_citation_count", sa.Integer(), nullable=False),
        sa.Column("invalid_citation_count", sa.Integer(), nullable=False),
    )
    op.create_index("ix_analysis_runs_document_id", "analysis_runs", ["document_id"])
    op.create_index("ix_analysis_runs_document_version_id", "analysis_runs", ["document_version_id"])

    op.create_table(
        "ai_calls",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("analysis_run_id", sa.String(length=36), sa.ForeignKey("analysis_runs.id"), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("prompt_version", sa.String(length=96), nullable=False),
        sa.Column("batch_sequence", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("total_tokens", sa.Integer(), nullable=True),
        sa.Column("estimated_cost", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
    )
    op.create_index("ix_ai_calls_analysis_run_id", "ai_calls", ["analysis_run_id"])

    op.create_table(
        "facts",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("analysis_run_id", sa.String(length=36), sa.ForeignKey("analysis_runs.id"), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("normalized_value", sa.String(length=512), nullable=True),
        sa.Column("value_type", sa.String(length=64), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_facts_analysis_run_id", "facts", ["analysis_run_id"])

    op.create_table(
        "fact_citations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("fact_id", sa.String(length=36), sa.ForeignKey("facts.id"), nullable=False),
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
    op.create_index("ix_fact_citations_fact_id", "fact_citations", ["fact_id"])
    op.create_index("ix_fact_citations_segment_id", "fact_citations", ["segment_id"])
    op.create_index("ix_fact_citations_document_id", "fact_citations", ["document_id"])
    op.create_index("ix_fact_citations_document_version_id", "fact_citations", ["document_version_id"])


def downgrade() -> None:
    op.drop_index("ix_fact_citations_document_version_id", table_name="fact_citations")
    op.drop_index("ix_fact_citations_document_id", table_name="fact_citations")
    op.drop_index("ix_fact_citations_segment_id", table_name="fact_citations")
    op.drop_index("ix_fact_citations_fact_id", table_name="fact_citations")
    op.drop_table("fact_citations")
    op.drop_index("ix_facts_analysis_run_id", table_name="facts")
    op.drop_table("facts")
    op.drop_index("ix_ai_calls_analysis_run_id", table_name="ai_calls")
    op.drop_table("ai_calls")
    op.drop_index("ix_analysis_runs_document_version_id", table_name="analysis_runs")
    op.drop_index("ix_analysis_runs_document_id", table_name="analysis_runs")
    op.drop_table("analysis_runs")
