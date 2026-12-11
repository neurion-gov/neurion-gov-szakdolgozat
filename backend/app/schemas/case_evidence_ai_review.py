from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.ai.schemas import CaseEvidenceAIReviewOutput
from app.schemas.case_evidence import CaseEvidenceResult, CaseSourceBlock
from app.schemas.case_evidence_review import ReviewBinding


class AIReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    expected_result_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class OllamaAIReviewRequest(AIReviewRequest):
    confirm_live: bool = Field(strict=True)


class OpenAIAIReviewRequest(AIReviewRequest):
    confirm_openai: bool = Field(strict=True)
    expected_openai_profile_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class CaseAIReviewRecord(BaseModel):
    format_version: Literal["case_evidence_ai_review_v1"] = "case_evidence_ai_review_v1"
    review_id: str
    binding: ReviewBinding
    recorded_at: datetime
    completed_at: datetime | None = None
    duration_ms: int | None = None
    outcome: str
    error: str | None = None
    review_input_sha256: str | None = None
    analyzer_request_sha256: str | None = None
    request_metadata: dict = Field(default_factory=dict)
    calls: dict = Field(
        default_factory=lambda: {"search": 0, "provider": 0, "generation": 0, "retry": 0, "fallback": 0}
    )
    proposal: CaseEvidenceAIReviewOutput | None = None
    sources: dict[str, CaseSourceBlock] = Field(default_factory=dict)
    mode: Literal["mock", "ollama", "openai"] = "mock"
    proposal_origin: Literal["MOCK_PLACEHOLDER", "SUBSTITUTED_SYNTHETIC_FIXTURE", "MODEL_OUTPUT"] = "MOCK_PLACEHOLDER"
    status: Literal["DRAFT"] = "DRAFT"
    human_review_required: Literal[True] = True
    human_review: None = None
    semantic_support_verified: Literal[False] = False
    calculation_eligible: Literal[False] = False


class CaseAIReviewContext(BaseModel):
    original: CaseEvidenceResult
    binding: ReviewBinding
    records: list[CaseAIReviewRecord]
