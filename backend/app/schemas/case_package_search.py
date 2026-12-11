from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_serializer

from app.schemas.case_package import DocumentRole, UTCDateTime
from app.schemas.document import ExtractedSegmentResponse
from app.schemas.question_search import QuestionSearchPlan
from app.schemas.retrieval import RetrievalVersion, SearchMode, SegmentSearchHit


class CaseSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    query: str = Field(min_length=1, max_length=200)
    search_mode: SearchMode = "all_terms"
    limit: int = Field(default=10, ge=1, le=20, strict=True)


class CaseSearchMember(BaseModel):
    member_id: str
    document_id: str | None
    document_version_id: str
    original_filename: str | None
    version: int | None
    role: DocumentRole
    origin: Literal["manual_local_user"]
    extraction_status: str | None
    status: Literal["SEARCHED", "UNAVAILABLE"] = "UNAVAILABLE"
    error_code: str | None = None
    message: str | None = None
    searched_segment_count: int = 0
    matched_segment_count: int = 0


class CaseSearchHit(SegmentSearchHit):
    member_id: str
    original_filename: str
    version: int
    role: DocumentRole
    role_origin: Literal["manual_local_user"]


class CaseSearchResult(BaseModel):
    id: str
    case_package_id: str
    package_name: str
    package_revision: int
    created_at: UTCDateTime
    query: str
    terms: list[str]
    search_mode: SearchMode
    retrieval_version: RetrievalVersion
    package_retrieval_version: Literal["case_package_lexical_v1"] = "case_package_lexical_v1"
    ranking_rule: Literal["score_desc_document_version_sequence_segment_asc"] = (
        "score_desc_document_version_sequence_segment_asc"
    )
    scope_sha256: str
    members: list[CaseSearchMember]
    scope_status: Literal["EMPTY_PACKAGE", "COMPLETE_SCOPE", "PARTIAL_SCOPE", "NO_SEARCHABLE_SOURCES"]
    outcome: Literal["EMPTY_PACKAGE", "NO_SEARCHABLE_SOURCES", "MATCHES", "NO_MATCH_IN_QUERY"]
    searched_version_count: int
    searched_segment_count: int
    total_hits: int
    limit: int
    has_more: bool
    hits: list[CaseSearchHit]
    semantic_support_verified: Literal[False] = False
    approval_verified: Literal[False] = False
    question_plan: QuestionSearchPlan | None = None

    @model_serializer(mode="wrap")
    def preserve_legacy_payload(self, handler):
        data = handler(self)
        if self.question_plan is None:
            data.pop("question_plan", None)
        return data


class CaseSearchSummary(BaseModel):
    id: str
    package_name: str
    package_revision: int
    created_at: UTCDateTime
    query: str
    search_mode: SearchMode
    outcome: str
    scope_status: str
    total_hits: int


class CaseSearchSource(BaseModel):
    search_id: str
    case_package_id: str
    document_id: str
    document_version_id: str
    original_filename: str
    version: int
    role: DocumentRole
    primary: ExtractedSegmentResponse
    context_segments: list[ExtractedSegmentResponse]
