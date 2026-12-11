"""Multi-version handoff; manual roles and valid citations are not semantic approval."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.ai.schemas import ReferencedFactOutput
from app.schemas.case_package import DocumentRole
from app.schemas.case_package_search import CaseSearchMember, CaseSearchResult
from app.schemas.evidence_analysis import EvidenceSessionRequest
from app.schemas.evidence_package import EvidenceSourceBlock, OmittedHit, OriginalHit, SelectedHit, TransferStatus
from app.schemas.retrieval import RetrievalVersion, SearchMode


class CaseEvidenceRequest(EvidenceSessionRequest):
    mode: Literal["mock", "ollama", "openai"] = "mock"
    confirm_openai: bool = Field(default=False, strict=True)
    expected_openai_profile_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class CaseHitOrigin(BaseModel):
    member_id: str
    document_id: str
    document_version_id: str
    original_filename: str
    version: int
    role: DocumentRole


class CaseSourceBlock(EvidenceSourceBlock, CaseHitOrigin):
    role_origin: Literal["manual_local_user"]


class CaseOriginalHit(OriginalHit, CaseHitOrigin):
    pass


class CaseSelectedHit(SelectedHit, CaseHitOrigin):
    pass


class CaseOmittedHit(OmittedHit, CaseHitOrigin):
    pass


class CaseSearchProvenance(BaseModel):
    search_id: str
    case_package_id: str
    package_name: str
    package_revision: int
    scope_sha256: str
    members: list[CaseSearchMember]
    scope_status: str
    searched_version_count: int
    searched_segment_count: int
    query: str
    terms: list[str]
    search_mode: SearchMode
    retrieval_version: RetrievalVersion
    package_retrieval_version: str
    limit: int
    total_hits: int
    returned_hit_count: int
    not_returned_by_search_count: int
    has_more: bool
    response_sha256: str


class CaseEvidencePackage(BaseModel):
    package_version: Literal["case_source_evidence_package_v1"] = "case_source_evidence_package_v1"
    content_kind: Literal["UNTRUSTED_SOURCE_DATA"] = "UNTRUSTED_SOURCE_DATA"
    semantic_support_verified: Literal[False] = False
    document_completeness_verified: Literal[False] = False
    token_context_verified: Literal[False] = False
    max_bytes: int
    selection_policy: Literal["ordered_atomic_hits_greedy_v1"] = "ordered_atomic_hits_greedy_v1"
    status: TransferStatus
    search: CaseSearchProvenance
    original_hits: list[CaseOriginalHit]
    selected_hits: list[CaseSelectedHit]
    omitted_hits: list[CaseOmittedHit]
    sources: list[CaseSourceBlock]


class CaseEvidenceClaim(ReferencedFactOutput):
    source_citations: list[CaseSourceBlock] = Field(min_length=1, max_length=5)


class CaseEvidenceResult(BaseModel):
    result_version: Literal["case_evidence_session_v1"] = "case_evidence_session_v1"
    request_id: str
    case_package_id: str
    question: str
    search_query: str
    search_mode: SearchMode
    mode: Literal["mock", "ollama", "openai"]
    created_at: datetime
    outcome: str
    error: str | None = None
    search: CaseSearchResult | None = None
    package: CaseEvidencePackage | None = None
    package_sha256: str | None = None
    request_metadata: dict = Field(default_factory=dict)
    claims: list[CaseEvidenceClaim] = Field(default_factory=list)
    calls: dict = Field(default_factory=dict)
    duration_ms: int = 0
    status: Literal["DRAFT"] = "DRAFT"
    human_review_required: Literal[True] = True
    semantic_support_verified: Literal[False] = False
    calculation_eligible: Literal[False] = False
