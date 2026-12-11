"""Manually assembled cases. Membership never owns or changes a source document."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.document import DocumentVersion, utc_now


class CasePackage(Base):
    __tablename__ = "case_packages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class CasePackageMember(Base):
    __tablename__ = "case_package_members"
    __table_args__ = (
        UniqueConstraint("case_package_id", "document_version_id", name="uq_case_package_version"),
        UniqueConstraint("case_package_id", "id", name="uq_case_package_member"),
        CheckConstraint(
            "role IN ('proposal','attachment','decision','contract','background')", name="ck_case_member_role"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    case_package_id: Mapped[str] = mapped_column(ForeignKey("case_packages.id"), nullable=False, index=True)
    document_version_id: Mapped[str] = mapped_column(ForeignKey("document_versions.id"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(24), nullable=False)
    origin: Mapped[str] = mapped_column(String(32), nullable=False, default="manual_local_user")
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    document_version: Mapped[DocumentVersion] = relationship(lazy="selectin")


class CasePackageRelation(Base):
    __tablename__ = "case_package_relations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["case_package_id", "decision_member_id"],
            ["case_package_members.case_package_id", "case_package_members.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["case_package_id", "proposal_member_id"],
            ["case_package_members.case_package_id", "case_package_members.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("decision_member_id", "proposal_member_id", name="uq_case_decision_proposal"),
        CheckConstraint("decision_member_id <> proposal_member_id", name="ck_case_relation_distinct"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    case_package_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    decision_member_id: Mapped[str] = mapped_column(String(36), nullable=False)
    proposal_member_id: Mapped[str] = mapped_column(String(36), nullable=False)
    note: Mapped[str] = mapped_column(String(1000), nullable=False)
    origin: Mapped[str] = mapped_column(String(32), nullable=False, default="manual_local_user")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
