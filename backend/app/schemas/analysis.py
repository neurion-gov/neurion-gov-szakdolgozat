from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel


class AICallResponse(BaseModel):
    id: str
    provider: str
    model: str
    prompt_version: str
    batch_sequence: int
    started_at: datetime
    completed_at: datetime | None
    latency_ms: int | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    estimated_cost: float | None
    status: str
    error_code: str | None

    model_config = {"from_attributes": True}


class FactCitationResponse(BaseModel):
    id: str
    segment_id: str
    document_id: str
    document_version_id: str
    page_number: int | None
    section: str | None
    source_start: int
    source_end: int
    source_excerpt: str

    model_config = {"from_attributes": True}


class FactResponse(BaseModel):
    id: str
    analysis_run_id: str
    category: str
    statement: str
    normalized_value: str | None
    value_type: str | None
    confidence: float
    status: str
    created_at: datetime
    citations: list[FactCitationResponse]

    model_config = {"from_attributes": True}


class GapFindingCitationResponse(BaseModel):
    id: str
    segment_id: str
    document_id: str
    document_version_id: str
    page_number: int | None
    section: str | None
    source_start: int
    source_end: int
    source_excerpt: str

    model_config = {"from_attributes": True}


class GapFindingResponse(BaseModel):
    id: str
    analysis_run_id: str
    category: str
    title: str
    description: str
    severity: str
    evidence_type: str
    related_fact_ids: list[str]
    absence_basis: dict | None
    confidence: float
    status: str
    created_at: datetime
    citations: list[GapFindingCitationResponse]

    model_config = {"from_attributes": True}


class ConsistencyFindingCitationResponse(BaseModel):
    id: str
    citation_role: str
    segment_id: str
    document_id: str
    document_version_id: str
    page_number: int | None
    section: str | None
    source_start: int
    source_end: int
    source_excerpt: str

    model_config = {"from_attributes": True}


class ConsistencyFindingResponse(BaseModel):
    id: str
    analysis_run_id: str
    category: str
    summary: str
    claim_a: str
    claim_b: str
    explanation: str
    confidence: float
    severity: str
    status: str
    created_at: datetime
    citations: list[ConsistencyFindingCitationResponse]

    model_config = {"from_attributes": True}


class FinancialItemCitationResponse(BaseModel):
    id: str
    segment_id: str
    document_id: str
    document_version_id: str
    page_number: int | None
    section: str | None
    source_start: int
    source_end: int
    source_excerpt: str

    model_config = {"from_attributes": True}


class FinancialItemResponse(BaseModel):
    id: str
    analysis_run_id: str
    statement: str
    financial_subject: str | None
    amount: Decimal | None
    currency: str
    vat_basis: str
    amount_type: str
    period: str
    fiscal_year: int | None
    funding_source: str | None
    confidence: float
    status: str
    created_at: datetime
    citations: list[FinancialItemCitationResponse]

    model_config = {"from_attributes": True}


class FinancialFindingCitationResponse(BaseModel):
    id: str
    segment_id: str
    document_id: str
    document_version_id: str
    page_number: int | None
    section: str | None
    source_start: int
    source_end: int
    source_excerpt: str

    model_config = {"from_attributes": True}


class FinancialFindingResponse(BaseModel):
    id: str
    analysis_run_id: str
    category: str
    title: str
    description: str
    severity: str
    evidence_type: str
    related_financial_item_ids: list[str]
    absence_basis: dict | None
    confidence: float
    status: str
    created_at: datetime
    citations: list[FinancialFindingCitationResponse]

    model_config = {"from_attributes": True}


class FinancialReviewQuestionCitationResponse(BaseModel):
    id: str
    segment_id: str
    document_id: str
    document_version_id: str
    page_number: int | None
    section: str | None
    source_start: int
    source_end: int
    source_excerpt: str

    model_config = {"from_attributes": True}


class FinancialReviewQuestionResponse(BaseModel):
    id: str
    analysis_run_id: str
    question: str
    rationale: str
    priority: str
    related_financial_item_ids: list[str]
    confidence: float
    status: str
    created_at: datetime
    citations: list[FinancialReviewQuestionCitationResponse]

    model_config = {"from_attributes": True}


class HumanReviewResponse(BaseModel):
    id: str
    analysis_run_id: str
    target_type: str
    target_id: str
    review_status: str
    reviewer_id: str | None
    note: str | None
    edited_payload: dict | None
    created_at: datetime

    model_config = {"from_attributes": True}


class AnalysisRunResponse(BaseModel):
    id: str
    document_id: str
    document_version_id: str
    analysis_type: str
    status: str
    provider: str
    model: str
    workflow_version: str
    prompt_version: str
    output_schema_version: str
    settings_snapshot: dict | None
    started_at: datetime
    completed_at: datetime | None
    error_code: str | None
    error_message: str | None
    duration_ms: int | None
    fact_count: int
    gap_count: int
    consistency_count: int
    financial_item_count: int
    financial_finding_count: int
    financial_question_count: int
    valid_citation_count: int
    invalid_citation_count: int
    ai_calls: list[AICallResponse]
    facts: list[FactResponse]
    gap_findings: list[GapFindingResponse]
    consistency_findings: list[ConsistencyFindingResponse]
    financial_items: list[FinancialItemResponse]
    financial_findings: list[FinancialFindingResponse]
    financial_review_questions: list[FinancialReviewQuestionResponse]
    human_reviews: list[HumanReviewResponse]

    model_config = {"from_attributes": True}
