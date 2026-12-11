"""HTTP contract: clients submit a query, never trusted packages or provider settings."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.analysis import AnalysisRunResponse
from app.schemas.document import DocumentVersionSummary
from app.schemas.evidence_package import EvidencePackage
from app.schemas.retrieval import SearchMode


class DocumentChoice(BaseModel):
    id: str
    original_filename: str
    versions: list[DocumentVersionSummary]


class EvidenceAnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=200)
    search_mode: SearchMode = "all_terms"


class EvidenceSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    question: str = Field(min_length=1, max_length=6000)
    search_query: str = Field(min_length=1, max_length=200)
    search_mode: SearchMode = "all_terms"
    mode: Literal["mock", "ollama"] = "mock"
    confirm_live: bool = Field(default=False, strict=True)

    @field_validator("question", "search_query")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A mező nem lehet üres.")
        return value


class MockEvidenceAnalysisResponse(BaseModel):
    mode: Literal["mock"] = "mock"
    outcome: str
    analysis: AnalysisRunResponse
    package: EvidencePackage | None
    human_review_required: Literal[True] = True
    semantic_support_verified: Literal[False] = False
    calculation_eligible: Literal[False] = False
