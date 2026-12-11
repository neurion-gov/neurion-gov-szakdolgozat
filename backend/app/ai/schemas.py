from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

FactCategory = Literal[
    "organization",
    "person",
    "role",
    "date",
    "deadline",
    "amount",
    "quantity",
    "identifier",
    "location",
    "legal_reference",
    "responsibility",
    "action",
    "decision",
    "objective",
    "condition",
    "other",
]

FactStatus = Literal["DRAFT"]


class SourceCitationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    segment_id: str = Field(min_length=1)
    page_number: int | None = None
    section: str | None = None
    source_start: int = Field(ge=0)
    source_end: int = Field(gt=0)
    source_excerpt: str = Field(min_length=1, max_length=500)


class StructuredFactOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fact_id: str = Field(min_length=1, max_length=96)
    category: FactCategory
    statement: str = Field(min_length=1, max_length=1000)
    normalized_value: str | None = Field(default=None, max_length=512)
    value_type: str | None = Field(default=None, max_length=64)
    confidence: float = Field(ge=0, le=1)
    source_citations: list[SourceCitationOutput] = Field(min_length=1, max_length=5)
    status: FactStatus = "DRAFT"


class FactExtractionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    facts: list[StructuredFactOutput] = Field(default_factory=list, max_length=50)


GapCategory = Literal[
    "missing_objective",
    "missing_decision_proposal",
    "missing_responsibility",
    "missing_deadline",
    "missing_amount",
    "missing_funding_source",
    "missing_implementation_detail",
    "missing_legal_reference",
    "ambiguous_information",
    "other",
]

GapSeverity = Literal["LOW", "MEDIUM", "HIGH"]
GapEvidenceType = Literal["SOURCE_CITED", "FACT_BASED_ABSENCE", "DOCUMENT_LEVEL_ABSENCE"]
GapStatus = Literal["DRAFT"]


class AbsenceBasisOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checked_categories: list[str] = Field(default_factory=list, max_length=20)
    checked_segments_count: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=1000)


class StructuredGapOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gap_id: str = Field(min_length=1, max_length=96)
    category: GapCategory
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1, max_length=1500)
    severity: GapSeverity
    evidence_type: GapEvidenceType
    related_fact_ids: list[str] = Field(default_factory=list, max_length=20)
    source_citations: list[SourceCitationOutput] = Field(default_factory=list, max_length=5)
    absence_basis: AbsenceBasisOutput | None = None
    confidence: float = Field(ge=0, le=1)
    status: GapStatus = "DRAFT"


class GapAnalysisOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gaps: list[StructuredGapOutput] = Field(default_factory=list, max_length=50)


ConsistencyCategory = Literal[
    "date_conflict",
    "deadline_conflict",
    "amount_conflict",
    "quantity_conflict",
    "responsibility_conflict",
    "organization_conflict",
    "identifier_conflict",
    "status_conflict",
    "scope_conflict",
    "condition_conflict",
    "other",
]

ConsistencySeverity = Literal["LOW", "MEDIUM", "HIGH"]
ConsistencyStatus = Literal["DRAFT"]
ConsistencyCitationRole = Literal["claim_a", "claim_b"]


class ConsistencyCitationOutput(SourceCitationOutput):
    citation_role: ConsistencyCitationRole


class StructuredConsistencyFindingOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    finding_id: str = Field(min_length=1, max_length=96)
    category: ConsistencyCategory
    summary: str = Field(min_length=1, max_length=1000)
    claim_a: str = Field(min_length=1, max_length=1000)
    claim_b: str = Field(min_length=1, max_length=1000)
    explanation: str = Field(min_length=1, max_length=1500)
    confidence: float = Field(ge=0, le=1)
    severity: ConsistencySeverity
    source_citations: list[ConsistencyCitationOutput] = Field(min_length=2, max_length=10)
    status: ConsistencyStatus = "DRAFT"


class ConsistencyAnalysisOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    findings: list[StructuredConsistencyFindingOutput] = Field(default_factory=list, max_length=50)


FinancialVatBasis = Literal["NET", "GROSS", "UNKNOWN"]
FinancialAmountType = Literal["ESTIMATED", "PLANNED", "APPROPRIATED", "CONTRACTED", "PAID", "UNKNOWN"]
FinancialPeriod = Literal["ONE_TIME", "MONTHLY", "ANNUAL", "MULTI_YEAR", "UNKNOWN"]
FinancialCurrency = Literal["HUF", "EUR", "USD", "UNKNOWN"]
FinancialStatus = Literal["DRAFT"]


class StructuredFinancialItemOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str = Field(min_length=1, max_length=96)
    statement: str = Field(min_length=1, max_length=1000)
    financial_subject: str | None = Field(
        default=None,
        max_length=255,
        description="The concrete financial object this amount describes, or null when not explicit.",
    )
    amount: str | None = Field(
        default=None,
        max_length=64,
        description="Decimal number with dot as decimal separator, or null when no amount can be normalized.",
    )
    currency: FinancialCurrency
    vat_basis: FinancialVatBasis
    amount_type: FinancialAmountType
    period: FinancialPeriod
    fiscal_year: int | None = Field(default=None, ge=1900, le=2200)
    funding_source: str | None = Field(default=None, max_length=512)
    confidence: float = Field(ge=0, le=1)
    source_citations: list[SourceCitationOutput] = Field(min_length=1, max_length=5)
    status: FinancialStatus = "DRAFT"


FinancialFindingCategory = Literal[
    "funding_reference_present",
    "missing_funding_reference",
    "missing_vat_basis",
    "missing_period",
    "missing_fiscal_year",
    "missing_currency",
    "amount_mismatch",
    "non_numeric_financial_risk",
    "prompt_injection_attempt",
    "other",
]

FinancialSeverity = Literal["LOW", "MEDIUM", "HIGH"]
FinancialEvidenceType = Literal["SOURCE_CITED", "ITEM_BASED", "DOCUMENT_LEVEL_ABSENCE", "DETERMINISTIC_CHECK"]


class StructuredFinancialFindingOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    finding_id: str = Field(min_length=1, max_length=96)
    category: FinancialFindingCategory
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1, max_length=1500)
    severity: FinancialSeverity
    evidence_type: FinancialEvidenceType
    related_financial_item_ids: list[str] = Field(default_factory=list, max_length=20)
    source_citations: list[SourceCitationOutput] = Field(default_factory=list, max_length=5)
    absence_basis: AbsenceBasisOutput | None = None
    confidence: float = Field(ge=0, le=1)
    status: FinancialStatus = "DRAFT"


QuestionPriority = Literal["LOW", "MEDIUM", "HIGH"]


class StructuredFinancialQuestionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: str = Field(min_length=1, max_length=96)
    question: str = Field(min_length=1, max_length=1000)
    rationale: str = Field(min_length=1, max_length=1500)
    priority: QuestionPriority
    related_financial_item_ids: list[str] = Field(default_factory=list, max_length=20)
    source_citations: list[SourceCitationOutput] = Field(default_factory=list, max_length=5)
    confidence: float = Field(ge=0, le=1)
    status: FinancialStatus = "DRAFT"


class FinancialReviewOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    financial_items: list[StructuredFinancialItemOutput] = Field(max_length=80)
    findings: list[StructuredFinancialFindingOutput] = Field(max_length=80)
    review_questions: list[StructuredFinancialQuestionOutput] = Field(max_length=80)


class SourceQuoteOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    segment_id: str = Field(min_length=1)
    source_excerpt: str = Field(min_length=1, max_length=500)


class QuotedFactOutput(StructuredFactOutput):
    source_citations: list[SourceQuoteOutput] = Field(min_length=1, max_length=5)


class QuoteFactExtractionOutput(FactExtractionOutput):
    facts: list[QuotedFactOutput] = Field(max_length=50)


class QuotedFinancialItemOutput(StructuredFinancialItemOutput):
    amount: str | None = Field(
        max_length=64,
        description="Required key. Decimal string without currency/group separators; null only when the source lacks an amount.",
    )
    amount_missing_reason: str | None = Field(default=None, max_length=500)
    source_citations: list[SourceQuoteOutput] = Field(min_length=1, max_length=5)

    @model_validator(mode="after")
    def require_missing_amount_evidence(self):
        if self.amount is None and not (self.amount_missing_reason or "").strip():
            raise ValueError("A null amount requires an explicit, source-supported amount_missing_reason")
        if self.amount is not None and self.amount_missing_reason is not None:
            raise ValueError("A known amount cannot have an amount_missing_reason")
        return self


class QuotedFinancialFindingOutput(StructuredFinancialFindingOutput):
    source_citations: list[SourceQuoteOutput] = Field(default_factory=list, max_length=5)


class QuotedFinancialQuestionOutput(StructuredFinancialQuestionOutput):
    source_citations: list[SourceQuoteOutput] = Field(min_length=1, max_length=5)


class QuoteFinancialReviewOutput(FinancialReviewOutput):
    financial_items: list[QuotedFinancialItemOutput] = Field(max_length=80)
    findings: list[QuotedFinancialFindingOutput] = Field(max_length=80)
    review_questions: list[QuotedFinancialQuestionOutput] = Field(max_length=80)


class EvidenceFinancialItemOutput(QuotedFinancialItemOutput):
    financial_subject: str | None = Field(max_length=255)
    fiscal_year: int | None = Field(ge=1900, le=2200)
    funding_source: str | None = Field(max_length=512)
    confidence: float = Field(ge=0, le=1, strict=True)


class EvidenceFinancialReviewOutput(QuoteFinancialReviewOutput):
    financial_items: list[EvidenceFinancialItemOutput] = Field(max_length=80)


class SourceElementReferenceOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(pattern=r"^e[0-9a-f]{12}$")


class ReferencedFactOutput(StructuredFactOutput):
    statement: str = Field(min_length=1, max_length=400)
    source_citations: list[SourceElementReferenceOutput] = Field(min_length=1, max_length=5)


class ReferencedFactExtractionOutput(FactExtractionOutput):
    facts: list[ReferencedFactOutput] = Field(max_length=50)


class EvidenceAnalysisOutput(ReferencedFactExtractionOutput):
    package_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    document_version_id: str = Field(min_length=1)


class CaseEvidenceAnalysisOutput(ReferencedFactExtractionOutput):
    package_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    scope_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class EvidenceReviewConcern(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Literal["PROPOSAL_AS_ADOPTED", "AMOUNT_ROLE_CHANGED", "DATE_ROLE_CHANGED", "DUPLICATION", "OTHER"]
    explanation: str = Field(min_length=1, max_length=1500)
    uncertainty: str | None = Field(max_length=1000)
    related_fact_ids: list[str] = Field(max_length=50)
    source_citations: list[SourceElementReferenceOutput] = Field(min_length=1, max_length=5)


class EvidenceClaimReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fact_id: str = Field(min_length=1, max_length=96)
    support_judgment: Literal["SUPPORTED", "PARTIAL", "CONTRADICTED", "NOT_ESTABLISHED", "UNCERTAIN"]
    explanation: str = Field(min_length=1, max_length=1500)
    uncertainty: str | None = Field(max_length=1000)
    source_citations: list[SourceElementReferenceOutput] = Field(min_length=1, max_length=5)
    concerns: list[EvidenceReviewConcern] = Field(max_length=8)


class EvidenceQuestionReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    part_id: str = Field(min_length=1, max_length=96)
    question_start: int = Field(ge=0)
    question_end: int = Field(gt=0)
    coverage_judgment: Literal["ADDRESSED", "PARTIAL", "UNANSWERED", "UNCERTAIN"]
    explanation: str = Field(min_length=1, max_length=1500)
    uncertainty: str | None = Field(max_length=1000)
    related_fact_ids: list[str] = Field(max_length=50)
    source_citations: list[SourceElementReferenceOutput] = Field(min_length=1, max_length=50)


class CaseEvidenceAIReviewOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    review_input_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    claim_reviews: list[EvidenceClaimReview] = Field(max_length=50)
    question_parts: list[EvidenceQuestionReview] = Field(min_length=1, max_length=20)


class EvidenceReviewConcernV2(EvidenceReviewConcern):
    related_fact_ids: list[str] = Field(
        max_length=50,
        description="OTHER original fact_ids involved in this concern, excluding the parent claim's fact_id. "
        "Choose from its allowed_related_fact_ids; use [] for a concern about that claim alone. "
        "Never use source_ids. DUPLICATION requires an actual other claim.",
    )
    source_citations: list[SourceElementReferenceOutput] = Field(
        min_length=1, max_length=5, description="Own evidence source_ids of the parent claim, not fact_ids."
    )


class EvidenceClaimReviewV2(EvidenceClaimReview):
    fact_id: str = Field(min_length=1, max_length=96, description="The current original claim being reviewed.")
    concerns: list[EvidenceReviewConcernV2] = Field(max_length=8)


class EvidenceQuestionReviewV2(EvidenceQuestionReview):
    related_fact_ids: list[str] = Field(
        max_length=50,
        description="Original fact_ids that address this question part, not source_ids. Any original claim "
        "may be listed; the concern-only self-reference ban does not apply here. Use [] if none addresses it.",
    )


class CaseEvidenceAIReviewOutputV2(CaseEvidenceAIReviewOutput):
    claim_reviews: list[EvidenceClaimReviewV2] = Field(max_length=50)
    question_parts: list[EvidenceQuestionReviewV2] = Field(min_length=1, max_length=20)


class ReferencedFinancialItemOutput(EvidenceFinancialItemOutput):
    source_citations: list[SourceElementReferenceOutput] = Field(min_length=1, max_length=5)


class ReferencedFinancialFindingOutput(StructuredFinancialFindingOutput):
    source_citations: list[SourceElementReferenceOutput] = Field(default_factory=list, max_length=5)


class ReferencedFinancialQuestionOutput(StructuredFinancialQuestionOutput):
    source_citations: list[SourceElementReferenceOutput] = Field(min_length=1, max_length=5)


class ReferencedFinancialReviewOutput(EvidenceFinancialReviewOutput):
    financial_items: list[ReferencedFinancialItemOutput] = Field(max_length=80)
    findings: list[ReferencedFinancialFindingOutput] = Field(max_length=80)
    review_questions: list[ReferencedFinancialQuestionOutput] = Field(max_length=80)


StructuredOutput = (
    FactExtractionOutput
    | GapAnalysisOutput
    | ConsistencyAnalysisOutput
    | FinancialReviewOutput
    | CaseEvidenceAIReviewOutput
)


def output_schema_version_for_prompt(prompt_version: str) -> str:
    if prompt_version == "case_source_evidence_review_v2":
        return "case_source_evidence_review_output_v2"
    if prompt_version == "case_source_evidence_review_v1":
        return "case_source_evidence_review_output_v1"
    if prompt_version == "case_source_evidence_analysis_v1":
        return "case_source_evidence_analysis_output_v1"
    if prompt_version == "source_evidence_analysis_v1":
        return "source_evidence_analysis_output_v1"
    if prompt_version == "fact_extraction_v3":
        return "fact_extraction_output_v3"
    if prompt_version == "financial_review_v6":
        return "financial_review_output_v6"
    if prompt_version == "financial_review_v5":
        return "financial_review_output_v5"
    if prompt_version == "financial_review_v4":
        return "financial_review_output_v4"
    if prompt_version == "fact_extraction_v2":
        return "fact_extraction_output_v2"
    if prompt_version == "financial_review_v3":
        return "financial_review_output_v3"
    if prompt_version == "financial_review_v2":
        return "financial_review_output_v2"
    if prompt_version == "consistency_analysis_v1":
        return "consistency_analysis_output_v1"
    if prompt_version == "financial_review_v1":
        return "financial_review_output_v1"
    if prompt_version == "gap_analysis_v1":
        return "gap_analysis_output_v1"
    if prompt_version == "fact_extraction_v1":
        return "fact_extraction_output_v1"
    return "unknown"


def output_schema_for_prompt(
    prompt_version: str,
) -> (
    type[FactExtractionOutput]
    | type[GapAnalysisOutput]
    | type[ConsistencyAnalysisOutput]
    | type[FinancialReviewOutput]
    | type[CaseEvidenceAIReviewOutput]
):
    if prompt_version == "case_source_evidence_review_v2":
        return CaseEvidenceAIReviewOutputV2
    if prompt_version == "case_source_evidence_review_v1":
        return CaseEvidenceAIReviewOutput
    if prompt_version == "case_source_evidence_analysis_v1":
        return CaseEvidenceAnalysisOutput
    if prompt_version == "source_evidence_analysis_v1":
        return EvidenceAnalysisOutput
    if prompt_version == "fact_extraction_v3":
        return ReferencedFactExtractionOutput
    if prompt_version == "financial_review_v6":
        return ReferencedFinancialReviewOutput
    if prompt_version in ("financial_review_v4", "financial_review_v5"):
        return EvidenceFinancialReviewOutput
    if prompt_version == "fact_extraction_v2":
        return QuoteFactExtractionOutput
    if prompt_version == "financial_review_v3":
        return QuoteFinancialReviewOutput
    if prompt_version == "consistency_analysis_v1":
        return ConsistencyAnalysisOutput
    if prompt_version in ("financial_review_v1", "financial_review_v2"):
        return FinancialReviewOutput
    if prompt_version == "gap_analysis_v1":
        return GapAnalysisOutput
    return FactExtractionOutput
