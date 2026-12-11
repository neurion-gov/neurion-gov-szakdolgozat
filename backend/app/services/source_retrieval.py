"""Read-only lexical retrieval. Search tokens never replace the original source."""

import logging
import re
import unicodedata
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.document import DocumentVersion
from app.schemas.document import ExtractedSegmentResponse
from app.schemas.retrieval import RetrievalVersion, SearchMatch, SearchMode, SegmentSearchHit, SegmentSearchResponse
from app.services.document_service import DocumentNotFoundError, get_document_version
from app.services.source_catalog import source_id

# Include decomposed accents in their original token; positions remain Python
# Unicode code-point offsets, just like stored citations (not UTF-16 offsets).
WORDS = re.compile(r"(?:[^\W_]|[\u0300-\u036f])+")
logger = logging.getLogger(__name__)
RETRIEVAL_VERSIONS: dict[SearchMode, RetrievalVersion] = {
    "all_terms": "scoped_lexical_v1",
    "any_term": "scoped_lexical_any_token_v1",
}


class RetrievalError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 422):
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


def normalize_token(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def query_terms(query: str) -> list[str]:
    if not isinstance(query, str) or not 1 <= len(query) <= 200:
        raise RetrievalError("INVALID_QUERY", "A keresőkifejezés hossza 1–200 karakter lehet.")
    terms = list(dict.fromkeys(normalize_token(m[0]) for m in WORDS.finditer(query) if any(c.isalnum() for c in m[0])))
    if not 1 <= len(terms) <= 20:
        raise RetrievalError("INVALID_QUERY", "Adjon meg 1–20 keresési szót vagy számot.")
    return terms


def scoped_version(db: Session, *, document_id: str, document_version_id: str) -> DocumentVersion:
    try:
        if not document_id or not document_version_id:
            raise ValueError
        document_id = str(UUID(document_id))
        document_version_id = str(UUID(document_version_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise RetrievalError("INVALID_SCOPE", "Dokumentum- és verzióazonosító szükséges.") from exc
    try:
        version = get_document_version(db, document_id=document_id, document_version_id=document_version_id)
    except DocumentNotFoundError as exc:
        raise RetrievalError("SCOPE_NOT_FOUND", "A dokumentumverzió ebben a hatókörben nem található.", 404) from exc
    if version.extraction_status != "processed":
        raise RetrievalError("SOURCE_NOT_READY", "A dokumentumverzió szövegkinyerése nem sikeres.", 409)
    for segment in version.segments:
        if (
            segment.document_version_id != version.id
            or segment.character_start < 0
            or segment.character_end - segment.character_start != len(segment.text)
        ):
            raise RetrievalError("INVALID_SOURCE_OFFSETS", "A tárolt forráspozíciók nem következetesek.", 409)
    return version


def search_segments(
    db: Session,
    *,
    document_id: str,
    document_version_id: str,
    query: str,
    limit: int = 10,
    search_mode: SearchMode = "all_terms",
) -> SegmentSearchResponse:
    if not isinstance(search_mode, str) or search_mode not in RETRIEVAL_VERSIONS:
        raise RetrievalError("INVALID_SEARCH_MODE", "Ismeretlen keresési mód.")
    terms = query_terms(query)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
        raise RetrievalError("INVALID_LIMIT", "A találati korlát 1–20 lehet.")
    version = scoped_version(db, document_id=document_id, document_version_id=document_version_id)
    segments = sorted(version.segments, key=lambda s: (s.sequence, s.id))
    candidates = []
    required = set(terms)
    for index, segment in enumerate(segments):
        tokens = [(normalize_token(m[0]), m.start(), m.end()) for m in WORDS.finditer(segment.text)]
        selected = [(term, start, end) for term, start, end in tokens if term in required]
        if not selected or (search_mode == "all_terms" and {term for term, _, _ in selected} != required):
            continue
        counts = {term: sum(t == term for t, _, _ in selected) for term in terms}
        # Integer ranking, no probability or semantic/financial confidence.
        sequence = [term for term, _, _ in tokens]
        phrase = any(sequence[i : i + len(terms)] == terms for i in range(len(sequence)))
        score = sum(min(count, 3) for count in counts.values()) + (5 if phrase else 0)
        matches = [
            SearchMatch(
                term=term,
                source_id=source_id(segment.id, start, end, segment.text[start:end]),
                source_start=start,
                source_end=end,
                document_start=segment.character_start + start,
                document_end=segment.character_start + end,
                source_excerpt=segment.text[start:end],
            )
            for term, start, end in selected
        ]
        candidates.append(
            SegmentSearchHit(
                document_id=version.document_id,
                document_version_id=version.id,
                segment_id=segment.id,
                sequence=segment.sequence,
                page_number=segment.page_number,
                section=segment.section,
                character_start=segment.character_start,
                character_end=segment.character_end,
                source_text=segment.text,
                matches=matches,
                context_segments=[
                    ExtractedSegmentResponse.model_validate(s) for s in segments[max(0, index - 1) : index + 2]
                ],
                rank=0,
                score=score,
            )
        )
    candidates.sort(key=lambda hit: (-hit.score, hit.sequence, hit.segment_id))
    for rank, hit in enumerate(candidates[:limit], 1):
        hit.rank = rank
    result = SegmentSearchResponse(
        search_mode=search_mode,
        retrieval_version=RETRIEVAL_VERSIONS[search_mode],
        document_id=version.document_id,
        document_version_id=version.id,
        query=query,
        terms=terms,
        total_hits=len(candidates),
        limit=limit,
        has_more=len(candidates) > limit,
        outcome="MATCHES" if candidates else "NO_MATCH_IN_QUERY",
        hits=candidates[:limit],
    )
    # Operational metadata only: do not log query text or original source content.
    logger.info(
        "source_retrieval_completed mode=%s version=%s",
        result.search_mode,
        result.retrieval_version,
        extra={
            "search_mode": result.search_mode,
            "retrieval_version": result.retrieval_version,
            "document_id": result.document_id,
            "document_version_id": result.document_version_id,
            "result_count": len(result.hits),
            "total_hits": result.total_hits,
            "result_limit": limit,
        },
    )
    return result
