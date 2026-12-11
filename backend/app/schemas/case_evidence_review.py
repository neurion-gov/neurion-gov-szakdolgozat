"""Human-only annotations; model outputs and calculation permissions remain untouched."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.case_evidence import CaseEvidenceResult, CaseSourceBlock
from app.schemas.case_package_search import CaseSearchMember

ReviewDecision = Literal["ACCEPTED", "REJECTED", "REVIEW_REQUIRED"]


class ReviewSourceReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(pattern=r"^e[0-9a-f]{12}$")
    document_version_id: UUID


class ClaimHumanReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fact_id: str = Field(min_length=1, max_length=96)
    decision: ReviewDecision
    rationale: str = Field(default="", max_length=1000)
    corrected_text: str | None = Field(default=None, min_length=1, max_length=1200)
    origin: Literal["HUMAN_REVIEW"] = "HUMAN_REVIEW"

    @field_validator("corrected_text")
    @classmethod
    def nonblank_correction(cls, value):
        if value is not None and not value.strip():
            raise ValueError("A javított szöveg nem lehet csupa szóköz.")
        return value


class HumanAddition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    addition_id: UUID
    statement: str = Field(min_length=1, max_length=1200)
    source_references: list[ReviewSourceReference] = Field(min_length=1, max_length=5)
    origin: Literal["HUMAN_ADDITION"] = "HUMAN_ADDITION"

    @field_validator("statement")
    @classmethod
    def nonblank_statement(cls, value):
        if not value.strip():
            raise ValueError("A kiegészítés szövege nem lehet üres.")
        return value

    @model_validator(mode="after")
    def unique_references(self):
        keys = [(r.source_id, r.document_version_id) for r in self.source_references]
        if len(keys) != len(set(keys)):
            raise ValueError("A hivatkozás ismétlődik.")
        return self


class ReviewDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    overall_decision: ReviewDecision | None = None
    overall_rationale: str = Field(default="", max_length=1000)
    claim_reviews: list[ClaimHumanReview] = Field(default_factory=list, max_length=50)
    human_additions: list[HumanAddition] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def unique_entries(self):
        if len({r.fact_id for r in self.claim_reviews}) != len(self.claim_reviews):
            raise ValueError("Egy állításhoz egy minősítés adható egy változatban.")
        if len({a.addition_id for a in self.human_additions}) != len(self.human_additions):
            raise ValueError("A kiegészítésazonosító ismétlődik.")
        return self


class ReviewSaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    submission_id: UUID
    base_revision: int = Field(ge=0, strict=True)
    expected_result_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    review: ReviewDraft


class ReviewBinding(BaseModel):
    case_package_id: str
    session_id: str
    result_sha256: str
    package_sha256: str | None
    scope_sha256: str | None
    members: list[CaseSearchMember]


class CaseHumanReviewRecord(BaseModel):
    format_version: Literal["case_evidence_human_review_v1"] = "case_evidence_human_review_v1"
    submission_id: UUID
    revision: int = Field(ge=1)
    binding: ReviewBinding
    recorded_at: datetime
    reviewer_id: None = None
    recording_method: Literal["local_review_form_submission"] = "local_review_form_submission"
    request_sha256: str
    previous_record_sha256: str | None
    review: ReviewDraft
    addition_sources: dict[str, list[CaseSourceBlock]]
    model_status: Literal["DRAFT"] = "DRAFT"
    calculation_eligible: Literal[False] = False
    semantic_support_verified: Literal[False] = False


class CaseHumanReviewContext(BaseModel):
    result: CaseEvidenceResult
    binding: ReviewBinding
    records: list[CaseHumanReviewRecord]
