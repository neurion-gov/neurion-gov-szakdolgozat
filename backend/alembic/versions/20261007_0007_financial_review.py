"""add structured financial review tables

Revision ID: 20261007_0007
Revises: 20261002_0006
Create Date: 2026-10-07
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261007_0007"
down_revision: str | None = "20261002_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "analysis_runs",
        sa.Column("financial_item_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "analysis_runs",
        sa.Column("financial_finding_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "analysis_runs",
        sa.Column("financial_question_count", sa.Integer(), nullable=False, server_default="0"),
    )

    op.create_table(
        "financial_items",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("analysis_run_id", sa.String(length=36), sa.ForeignKey("analysis_runs.id"), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("currency", sa.String(length=16), nullable=False),
        sa.Column("vat_basis", sa.String(length=16), nullable=False),
        sa.Column("amount_type", sa.String(length=32), nullable=False),
        sa.Column("period", sa.String(length=32), nullable=False),
        sa.Column("fiscal_year", sa.Integer(), nullable=True),
        sa.Column("funding_source", sa.String(length=512), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_financial_items_analysis_run_id", "financial_items", ["analysis_run_id"])

    op.create_table(
        "financial_item_citations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("financial_item_id", sa.String(length=36), sa.ForeignKey("financial_items.id"), nullable=False),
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
    op.create_index("ix_financial_item_citations_financial_item_id", "financial_item_citations", ["financial_item_id"])
    op.create_index("ix_financial_item_citations_segment_id", "financial_item_citations", ["segment_id"])
    op.create_index("ix_financial_item_citations_document_id", "financial_item_citations", ["document_id"])
    op.create_index(
        "ix_financial_item_citations_document_version_id",
        "financial_item_citations",
        ["document_version_id"],
    )

    op.create_table(
        "financial_findings",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("analysis_run_id", sa.String(length=36), sa.ForeignKey("analysis_runs.id"), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("evidence_type", sa.String(length=32), nullable=False),
        sa.Column("related_financial_item_ids", sa.JSON(), nullable=False),
        sa.Column("absence_basis", sa.JSON(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_financial_findings_analysis_run_id", "financial_findings", ["analysis_run_id"])

    op.create_table(
        "financial_finding_citations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "financial_finding_id",
            sa.String(length=36),
            sa.ForeignKey("financial_findings.id"),
            nullable=False,
        ),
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
        "ix_financial_finding_citations_financial_finding_id",
        "financial_finding_citations",
        ["financial_finding_id"],
    )
    op.create_index("ix_financial_finding_citations_segment_id", "financial_finding_citations", ["segment_id"])
    op.create_index("ix_financial_finding_citations_document_id", "financial_finding_citations", ["document_id"])
    op.create_index(
        "ix_financial_finding_citations_document_version_id",
        "financial_finding_citations",
        ["document_version_id"],
    )

    op.create_table(
        "financial_review_questions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("analysis_run_id", sa.String(length=36), sa.ForeignKey("analysis_runs.id"), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("priority", sa.String(length=16), nullable=False),
        sa.Column("related_financial_item_ids", sa.JSON(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_financial_review_questions_analysis_run_id",
        "financial_review_questions",
        ["analysis_run_id"],
    )

    op.create_table(
        "financial_review_question_citations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "financial_question_id",
            sa.String(length=36),
            sa.ForeignKey("financial_review_questions.id"),
            nullable=False,
        ),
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
        "ix_financial_review_question_citations_financial_question_id",
        "financial_review_question_citations",
        ["financial_question_id"],
    )
    op.create_index(
        "ix_financial_review_question_citations_segment_id",
        "financial_review_question_citations",
        ["segment_id"],
    )
    op.create_index(
        "ix_financial_review_question_citations_document_id",
        "financial_review_question_citations",
        ["document_id"],
    )
    op.create_index(
        "ix_financial_review_question_citations_document_version_id",
        "financial_review_question_citations",
        ["document_version_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_financial_review_question_citations_document_version_id",
        table_name="financial_review_question_citations",
    )
    op.drop_index(
        "ix_financial_review_question_citations_document_id", table_name="financial_review_question_citations"
    )
    op.drop_index("ix_financial_review_question_citations_segment_id", table_name="financial_review_question_citations")
    op.drop_index(
        "ix_financial_review_question_citations_financial_question_id",
        table_name="financial_review_question_citations",
    )
    op.drop_table("financial_review_question_citations")
    op.drop_index("ix_financial_review_questions_analysis_run_id", table_name="financial_review_questions")
    op.drop_table("financial_review_questions")
    op.drop_index("ix_financial_finding_citations_document_version_id", table_name="financial_finding_citations")
    op.drop_index("ix_financial_finding_citations_document_id", table_name="financial_finding_citations")
    op.drop_index("ix_financial_finding_citations_segment_id", table_name="financial_finding_citations")
    op.drop_index(
        "ix_financial_finding_citations_financial_finding_id",
        table_name="financial_finding_citations",
    )
    op.drop_table("financial_finding_citations")
    op.drop_index("ix_financial_findings_analysis_run_id", table_name="financial_findings")
    op.drop_table("financial_findings")
    op.drop_index("ix_financial_item_citations_document_version_id", table_name="financial_item_citations")
    op.drop_index("ix_financial_item_citations_document_id", table_name="financial_item_citations")
    op.drop_index("ix_financial_item_citations_segment_id", table_name="financial_item_citations")
    op.drop_index("ix_financial_item_citations_financial_item_id", table_name="financial_item_citations")
    op.drop_table("financial_item_citations")
    op.drop_index("ix_financial_items_analysis_run_id", table_name="financial_items")
    op.drop_table("financial_items")
    op.drop_column("analysis_runs", "financial_question_count")
    op.drop_column("analysis_runs", "financial_finding_count")
    op.drop_column("analysis_runs", "financial_item_count")
