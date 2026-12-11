"""A source handoff contract, not a model prompt or financial finding."""

from typing import Literal

from pydantic import BaseModel

from app.schemas.retrieval import RetrievalVersion, SearchMatch, SearchMode

TransferStatus = Literal["NO_SEARCH_HITS", "NO_HITS_FIT", "PARTIAL_TRANSFER", "ALL_RETURNED_HITS_INCLUDED"]


class SearchProvenance(BaseModel):
    document_id: str
    document_version_id: str
    query: str
    terms: list[str]
    search_mode: SearchMode
    retrieval_version: RetrievalVersion
    limit: int
    total_hits: int
    returned_hit_count: int
    not_returned_by_search_count: int
    has_more: bool
    response_sha256: str


class EvidenceSourceBlock(BaseModel):
    source_id: str
    document_id: str
    document_version_id: str
    segment_id: str
    sequence: int
    page_number: int | None
    section: str | None
    segment_type: str
    source_start: int
    source_end: int
    document_start: int
    document_end: int
    exact_text: str


class OriginalHit(BaseModel):
    input_position: int
    rank: int
    score: int
    segment_id: str


class EvidenceMatch(SearchMatch):
    # source_id resolves a full package block; this retains the external token ID.
    original_search_source_id: str


class SelectedHit(OriginalHit):
    primary_source_id: str
    # Retains the input context order, even if the primary also occurs here.
    context_source_ids: list[str]
    matches: list[EvidenceMatch]


class OmittedHit(OriginalHit):
    reason: Literal["BYTE_LIMIT_AT_SELECTION"] = "BYTE_LIMIT_AT_SELECTION"


class EvidencePackage(BaseModel):
    package_version: Literal["source_evidence_package_v2"] = "source_evidence_package_v2"
    content_kind: Literal["UNTRUSTED_SOURCE_DATA"] = "UNTRUSTED_SOURCE_DATA"
    semantic_support_verified: Literal[False] = False
    document_completeness_verified: Literal[False] = False
    token_context_verified: Literal[False] = False
    max_bytes: int
    selection_policy: Literal["ordered_atomic_hits_greedy_v1"] = "ordered_atomic_hits_greedy_v1"
    status: TransferStatus
    search: SearchProvenance
    original_hits: list[OriginalHit]
    selected_hits: list[SelectedHit]
    omitted_hits: list[OmittedHit]
    sources: list[EvidenceSourceBlock]
