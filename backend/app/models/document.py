import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    document_type: Mapped[str] = mapped_column(String(16), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    processing_status: Mapped[str] = mapped_column(String(32), default="uploaded", nullable=False)
    extraction_status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    character_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), default="uploaded_file", nullable=False)

    versions: Mapped[list["DocumentVersion"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
    )
    analysis_runs: Mapped[list["AnalysisRun"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
    )


class DocumentVersion(Base):
    __tablename__ = "document_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    extraction_status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    character_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    parser_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parser_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    extraction_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    document: Mapped[Document] = relationship(back_populates="versions")
    segments: Mapped[list["ExtractedSegment"]] = relationship(
        back_populates="document_version",
        cascade="all, delete-orphan",
        order_by="ExtractedSegment.sequence",
    )
    analysis_runs: Mapped[list["AnalysisRun"]] = relationship(back_populates="document_version")


class ExtractedSegment(Base):
    __tablename__ = "extracted_segments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_version_id: Mapped[str] = mapped_column(
        ForeignKey("document_versions.id"),
        nullable=False,
        index=True,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section: Mapped[str | None] = mapped_column(String(255), nullable=True)
    segment_type: Mapped[str] = mapped_column(String(32), default="text", nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    character_start: Mapped[int] = mapped_column(Integer, nullable=False)
    character_end: Mapped[int] = mapped_column(Integer, nullable=False)

    document_version: Mapped[DocumentVersion] = relationship(back_populates="segments")
    fact_citations: Mapped[list["FactCitation"]] = relationship(back_populates="segment")
    gap_finding_citations: Mapped[list["GapFindingCitation"]] = relationship(back_populates="segment")
    consistency_finding_citations: Mapped[list["ConsistencyFindingCitation"]] = relationship(back_populates="segment")
    financial_item_citations: Mapped[list["FinancialItemCitation"]] = relationship(back_populates="segment")
    financial_finding_citations: Mapped[list["FinancialFindingCitation"]] = relationship(back_populates="segment")
    financial_question_citations: Mapped[list["FinancialReviewQuestionCitation"]] = relationship(
        back_populates="segment"
    )


class AnalysisRun(Base):
    __tablename__ = "analysis_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), nullable=False, index=True)
    document_version_id: Mapped[str] = mapped_column(
        ForeignKey("document_versions.id"),
        nullable=False,
        index=True,
    )
    analysis_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    workflow_version: Mapped[str] = mapped_column(String(96), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(96), nullable=False)
    output_schema_version: Mapped[str] = mapped_column(String(96), default="unknown", nullable=False)
    settings_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fact_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    gap_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    consistency_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    financial_item_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    financial_finding_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    financial_question_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    valid_citation_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    invalid_citation_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    document: Mapped[Document] = relationship(back_populates="analysis_runs")
    document_version: Mapped[DocumentVersion] = relationship(back_populates="analysis_runs")
    ai_calls: Mapped[list["AICall"]] = relationship(
        back_populates="analysis_run",
        cascade="all, delete-orphan",
    )
    facts: Mapped[list["Fact"]] = relationship(
        back_populates="analysis_run",
        cascade="all, delete-orphan",
        order_by="Fact.created_at",
    )
    gap_findings: Mapped[list["GapFinding"]] = relationship(
        back_populates="analysis_run",
        cascade="all, delete-orphan",
        order_by="GapFinding.created_at",
    )
    consistency_findings: Mapped[list["ConsistencyFinding"]] = relationship(
        back_populates="analysis_run",
        cascade="all, delete-orphan",
        order_by="ConsistencyFinding.created_at",
    )
    financial_items: Mapped[list["FinancialItem"]] = relationship(
        back_populates="analysis_run",
        cascade="all, delete-orphan",
        order_by="FinancialItem.created_at",
    )
    financial_findings: Mapped[list["FinancialFinding"]] = relationship(
        back_populates="analysis_run",
        cascade="all, delete-orphan",
        order_by="FinancialFinding.created_at",
    )
    financial_review_questions: Mapped[list["FinancialReviewQuestion"]] = relationship(
        back_populates="analysis_run",
        cascade="all, delete-orphan",
        order_by="FinancialReviewQuestion.created_at",
    )
    human_reviews: Mapped[list["HumanReview"]] = relationship(
        back_populates="analysis_run",
        cascade="all, delete-orphan",
        order_by="HumanReview.created_at",
    )


class AICall(Base):
    __tablename__ = "ai_calls"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    analysis_run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(96), nullable=False)
    batch_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimated_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    analysis_run: Mapped[AnalysisRun] = relationship(back_populates="ai_calls")


class Fact(Base):
    __tablename__ = "facts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    analysis_run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_value: Mapped[str | None] = mapped_column(String(512), nullable=True)
    value_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="DRAFT", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    analysis_run: Mapped[AnalysisRun] = relationship(back_populates="facts")
    citations: Mapped[list["FactCitation"]] = relationship(
        back_populates="fact",
        cascade="all, delete-orphan",
        order_by="FactCitation.id",
    )


class FactCitation(Base):
    __tablename__ = "fact_citations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    fact_id: Mapped[str] = mapped_column(ForeignKey("facts.id"), nullable=False, index=True)
    segment_id: Mapped[str] = mapped_column(ForeignKey("extracted_segments.id"), nullable=False, index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), nullable=False, index=True)
    document_version_id: Mapped[str] = mapped_column(
        ForeignKey("document_versions.id"),
        nullable=False,
        index=True,
    )
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_start: Mapped[int] = mapped_column(Integer, nullable=False)
    source_end: Mapped[int] = mapped_column(Integer, nullable=False)
    source_excerpt: Mapped[str] = mapped_column(Text, nullable=False)

    fact: Mapped[Fact] = relationship(back_populates="citations")
    segment: Mapped[ExtractedSegment] = relationship(back_populates="fact_citations")


class GapFinding(Base):
    __tablename__ = "gap_findings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    analysis_run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    evidence_type: Mapped[str] = mapped_column(String(32), nullable=False)
    related_fact_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    absence_basis: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="DRAFT", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    analysis_run: Mapped[AnalysisRun] = relationship(back_populates="gap_findings")
    citations: Mapped[list["GapFindingCitation"]] = relationship(
        back_populates="gap_finding",
        cascade="all, delete-orphan",
        order_by="GapFindingCitation.id",
    )


class GapFindingCitation(Base):
    __tablename__ = "gap_finding_citations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    gap_finding_id: Mapped[str] = mapped_column(ForeignKey("gap_findings.id"), nullable=False, index=True)
    segment_id: Mapped[str] = mapped_column(ForeignKey("extracted_segments.id"), nullable=False, index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), nullable=False, index=True)
    document_version_id: Mapped[str] = mapped_column(
        ForeignKey("document_versions.id"),
        nullable=False,
        index=True,
    )
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_start: Mapped[int] = mapped_column(Integer, nullable=False)
    source_end: Mapped[int] = mapped_column(Integer, nullable=False)
    source_excerpt: Mapped[str] = mapped_column(Text, nullable=False)

    gap_finding: Mapped[GapFinding] = relationship(back_populates="citations")
    segment: Mapped[ExtractedSegment] = relationship(back_populates="gap_finding_citations")


class ConsistencyFinding(Base):
    __tablename__ = "consistency_findings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    analysis_run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    claim_a: Mapped[str] = mapped_column(Text, nullable=False)
    claim_b: Mapped[str] = mapped_column(Text, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="DRAFT", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    analysis_run: Mapped[AnalysisRun] = relationship(back_populates="consistency_findings")
    citations: Mapped[list["ConsistencyFindingCitation"]] = relationship(
        back_populates="consistency_finding",
        cascade="all, delete-orphan",
        order_by="ConsistencyFindingCitation.id",
    )


class ConsistencyFindingCitation(Base):
    __tablename__ = "consistency_finding_citations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    consistency_finding_id: Mapped[str] = mapped_column(
        ForeignKey("consistency_findings.id"),
        nullable=False,
        index=True,
    )
    citation_role: Mapped[str] = mapped_column(String(16), nullable=False)
    segment_id: Mapped[str] = mapped_column(ForeignKey("extracted_segments.id"), nullable=False, index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), nullable=False, index=True)
    document_version_id: Mapped[str] = mapped_column(
        ForeignKey("document_versions.id"),
        nullable=False,
        index=True,
    )
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_start: Mapped[int] = mapped_column(Integer, nullable=False)
    source_end: Mapped[int] = mapped_column(Integer, nullable=False)
    source_excerpt: Mapped[str] = mapped_column(Text, nullable=False)

    consistency_finding: Mapped[ConsistencyFinding] = relationship(back_populates="citations")
    segment: Mapped[ExtractedSegment] = relationship(back_populates="consistency_finding_citations")


class FinancialItem(Base):
    __tablename__ = "financial_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    analysis_run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), nullable=False, index=True)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    financial_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(16), nullable=False)
    vat_basis: Mapped[str] = mapped_column(String(16), nullable=False)
    amount_type: Mapped[str] = mapped_column(String(32), nullable=False)
    period: Mapped[str] = mapped_column(String(32), nullable=False)
    fiscal_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    funding_source: Mapped[str | None] = mapped_column(String(512), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="DRAFT", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    analysis_run: Mapped[AnalysisRun] = relationship(back_populates="financial_items")
    citations: Mapped[list["FinancialItemCitation"]] = relationship(
        back_populates="financial_item",
        cascade="all, delete-orphan",
        order_by="FinancialItemCitation.id",
    )


class FinancialItemCitation(Base):
    __tablename__ = "financial_item_citations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    financial_item_id: Mapped[str] = mapped_column(ForeignKey("financial_items.id"), nullable=False, index=True)
    segment_id: Mapped[str] = mapped_column(ForeignKey("extracted_segments.id"), nullable=False, index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), nullable=False, index=True)
    document_version_id: Mapped[str] = mapped_column(
        ForeignKey("document_versions.id"),
        nullable=False,
        index=True,
    )
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_start: Mapped[int] = mapped_column(Integer, nullable=False)
    source_end: Mapped[int] = mapped_column(Integer, nullable=False)
    source_excerpt: Mapped[str] = mapped_column(Text, nullable=False)

    financial_item: Mapped[FinancialItem] = relationship(back_populates="citations")
    segment: Mapped[ExtractedSegment] = relationship(back_populates="financial_item_citations")


class FinancialFinding(Base):
    __tablename__ = "financial_findings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    analysis_run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    evidence_type: Mapped[str] = mapped_column(String(32), nullable=False)
    related_financial_item_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    absence_basis: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="DRAFT", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    analysis_run: Mapped[AnalysisRun] = relationship(back_populates="financial_findings")
    citations: Mapped[list["FinancialFindingCitation"]] = relationship(
        back_populates="financial_finding",
        cascade="all, delete-orphan",
        order_by="FinancialFindingCitation.id",
    )


class FinancialFindingCitation(Base):
    __tablename__ = "financial_finding_citations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    financial_finding_id: Mapped[str] = mapped_column(ForeignKey("financial_findings.id"), nullable=False, index=True)
    segment_id: Mapped[str] = mapped_column(ForeignKey("extracted_segments.id"), nullable=False, index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), nullable=False, index=True)
    document_version_id: Mapped[str] = mapped_column(
        ForeignKey("document_versions.id"),
        nullable=False,
        index=True,
    )
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_start: Mapped[int] = mapped_column(Integer, nullable=False)
    source_end: Mapped[int] = mapped_column(Integer, nullable=False)
    source_excerpt: Mapped[str] = mapped_column(Text, nullable=False)

    financial_finding: Mapped[FinancialFinding] = relationship(back_populates="citations")
    segment: Mapped[ExtractedSegment] = relationship(back_populates="financial_finding_citations")


class FinancialReviewQuestion(Base):
    __tablename__ = "financial_review_questions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    analysis_run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), nullable=False, index=True)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[str] = mapped_column(String(16), nullable=False)
    related_financial_item_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="DRAFT", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    analysis_run: Mapped[AnalysisRun] = relationship(back_populates="financial_review_questions")
    citations: Mapped[list["FinancialReviewQuestionCitation"]] = relationship(
        back_populates="financial_review_question",
        cascade="all, delete-orphan",
        order_by="FinancialReviewQuestionCitation.id",
    )


class FinancialReviewQuestionCitation(Base):
    __tablename__ = "financial_review_question_citations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    financial_question_id: Mapped[str] = mapped_column(
        ForeignKey("financial_review_questions.id"),
        nullable=False,
        index=True,
    )
    segment_id: Mapped[str] = mapped_column(ForeignKey("extracted_segments.id"), nullable=False, index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), nullable=False, index=True)
    document_version_id: Mapped[str] = mapped_column(
        ForeignKey("document_versions.id"),
        nullable=False,
        index=True,
    )
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_start: Mapped[int] = mapped_column(Integer, nullable=False)
    source_end: Mapped[int] = mapped_column(Integer, nullable=False)
    source_excerpt: Mapped[str] = mapped_column(Text, nullable=False)

    financial_review_question: Mapped[FinancialReviewQuestion] = relationship(back_populates="citations")
    segment: Mapped[ExtractedSegment] = relationship(back_populates="financial_question_citations")


class HumanReview(Base):
    __tablename__ = "human_reviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    analysis_run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    review_status: Mapped[str] = mapped_column(String(32), nullable=False)
    reviewer_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    edited_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    analysis_run: Mapped[AnalysisRun] = relationship(back_populates="human_reviews")


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id"), nullable=True, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    context: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
