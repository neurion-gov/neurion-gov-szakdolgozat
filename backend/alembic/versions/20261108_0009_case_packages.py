"""Manual, version-pinned case packages and structured audit context.

Revision ID: 20261108_0009
Revises: 20261102_0008
"""

import sqlalchemy as sa

from alembic import op

revision = "20261108_0009"
down_revision = "20261102_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("audit_events", sa.Column("context", sa.JSON(), nullable=True))
    op.create_table(
        "case_packages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "case_package_members",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("case_package_id", sa.String(36), sa.ForeignKey("case_packages.id"), nullable=False),
        sa.Column("document_version_id", sa.String(36), sa.ForeignKey("document_versions.id"), nullable=False),
        sa.Column("role", sa.String(24), nullable=False),
        sa.Column("origin", sa.String(32), nullable=False),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("case_package_id", "document_version_id", name="uq_case_package_version"),
        sa.UniqueConstraint("case_package_id", "id", name="uq_case_package_member"),
        sa.CheckConstraint(
            "role IN ('proposal','attachment','decision','contract','background')", name="ck_case_member_role"
        ),
    )
    op.create_index("ix_case_package_members_case_package_id", "case_package_members", ["case_package_id"])
    op.create_index("ix_case_package_members_document_version_id", "case_package_members", ["document_version_id"])
    op.create_table(
        "case_package_relations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("case_package_id", sa.String(36), nullable=False),
        sa.Column("decision_member_id", sa.String(36), nullable=False),
        sa.Column("proposal_member_id", sa.String(36), nullable=False),
        sa.Column("note", sa.String(1000), nullable=False),
        sa.Column("origin", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["case_package_id", "decision_member_id"],
            ["case_package_members.case_package_id", "case_package_members.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["case_package_id", "proposal_member_id"],
            ["case_package_members.case_package_id", "case_package_members.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("decision_member_id", "proposal_member_id", name="uq_case_decision_proposal"),
        sa.CheckConstraint("decision_member_id <> proposal_member_id", name="ck_case_relation_distinct"),
    )
    op.create_index("ix_case_package_relations_case_package_id", "case_package_relations", ["case_package_id"])


def downgrade() -> None:
    op.drop_table("case_package_relations")
    op.drop_table("case_package_members")
    op.drop_table("case_packages")
    op.drop_column("audit_events", "context")
