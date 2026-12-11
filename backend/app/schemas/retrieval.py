from typing import Literal

from pydantic import BaseModel

from app.schemas.document import ExtractedSegmentResponse

SearchMode = Literal["all_terms", "any_term"]
RetrievalVersion = Literal["scoped_lexical_v1", "scoped_lexical_any_token_v1"]


class SearchMatch(BaseModel):
    term: str
    source_id: str
    source_start: int
    source_end: int
    document_start: int
    document_end: int
    source_excerpt: str


class SegmentSearchHit(BaseModel):
    document_id: str
    document_version_id: str
    segment_id: str
    sequence: int
    page_number: int | None
    section: str | None
    character_start: int
    character_end: int
    source_text: str
    matches: list[SearchMatch]
    context_segments: list[ExtractedSegmentResponse]
    context_truncated: Literal[False] = False
    rank: int
    score: int


class SegmentSearchResponse(BaseModel):
    retrieval_version: RetrievalVersion = "scoped_lexical_v1"
    search_mode: SearchMode = "all_terms"
    document_id: str
    document_version_id: str
    query: str
    terms: list[str]
    total_hits: int
    limit: int
    has_more: bool
    outcome: Literal["MATCHES", "NO_MATCH_IN_QUERY"]
    semantic_support_verified: Literal[False] = False
    hits: list[SegmentSearchHit]
