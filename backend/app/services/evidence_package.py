"""Deterministic, source-verified, byte-bounded evidence handoff without generation."""

import hashlib
import json
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.document import DocumentVersion, ExtractedSegment
from app.schemas.document import ExtractedSegmentResponse
from app.schemas.evidence_package import (
    EvidenceMatch,
    EvidencePackage,
    EvidenceSourceBlock,
    OmittedHit,
    OriginalHit,
    SearchProvenance,
    SelectedHit,
)
from app.schemas.retrieval import SegmentSearchResponse
from app.services.source_catalog import source_id
from app.services.source_retrieval import RETRIEVAL_VERSIONS, WORDS, normalize_token, query_terms, scoped_version


class EvidencePackageError(Exception):
    def __init__(self, code: str, message: str, *, input_position: int | None = None):
        self.code = code
        self.input_position = input_position
        super().__init__(message)


def canonical_json(value: dict) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def serialize_package(package: EvidencePackage) -> bytes:
    return canonical_json(package.model_dump(mode="json"))


@dataclass(frozen=True)
class EvidenceTransfer:
    # Only these exact bytes are handed off; parsing cannot mutate the frozen transfer.
    payload: bytes

    @property
    def byte_size(self) -> int:
        return len(self.payload)

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.payload).hexdigest()

    @property
    def package(self) -> EvidencePackage:
        return EvidencePackage.model_validate_json(self.payload)


def build_evidence_package(
    db: Session,
    response: SegmentSearchResponse,
    *,
    document_id: str,
    document_version_id: str,
    max_bytes: int,
) -> EvidenceTransfer:
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 1:
        raise EvidencePackageError("INVALID_BYTE_LIMIT", "Positive integer byte limit required")
    with db.no_autoflush:
        version = scoped_version(db, document_id=document_id, document_version_id=document_version_id)
        # Read columns, not identity-map objects: recheck the current stored source
        # even if this Session previously loaded the search snapshot.
        stored_document_id, stored_status = db.execute(
            select(DocumentVersion.document_id, DocumentVersion.extraction_status).where(
                DocumentVersion.id == version.id
            )
        ).one()
        rows = (
            db.execute(select(ExtractedSegment.__table__).where(ExtractedSegment.document_version_id == version.id))
            .mappings()
            .all()
        )
    if stored_status != "processed":
        raise EvidencePackageError("SOURCE_NOT_READY", "Stored source is no longer processed")
    if (response.document_id, response.document_version_id) != (stored_document_id, version.id):
        raise EvidencePackageError("RESPONSE_SCOPE_MISMATCH", "Search response does not belong to requested scope")
    if response.search_mode not in ("all_terms", "any_term"):
        raise EvidencePackageError("INVALID_SEARCH_METADATA", "Unknown search mode")
    if (
        response.retrieval_version != RETRIEVAL_VERSIONS[response.search_mode]
        or response.terms != query_terms(response.query)
        or not 1 <= response.limit <= 20
        or len(response.hits) > response.limit
        or response.total_hits < len(response.hits)
        or response.has_more != (response.total_hits > len(response.hits))
        or response.outcome != ("MATCHES" if response.total_hits else "NO_MATCH_IN_QUERY")
        or (response.total_hits > 0 and not response.hits)
    ):
        raise EvidencePackageError("INVALID_SEARCH_METADATA", "Inconsistent search mode, version, terms or counts")

    originals = {row["id"]: ExtractedSegmentResponse.model_validate(row) for row in rows}
    if any(s.character_start < 0 or s.character_end - s.character_start != len(s.text) for s in originals.values()):
        raise EvidencePackageError("INVALID_SOURCE_OFFSETS", "Stored source offsets are inconsistent")
    blocks: dict[str, EvidenceSourceBlock] = {}
    verified_hits = []

    def block(segment: ExtractedSegmentResponse) -> str:
        key = source_id(segment.id, 0, len(segment.text), segment.text)
        value = EvidenceSourceBlock(
            source_id=key,
            document_id=stored_document_id,
            document_version_id=version.id,
            segment_id=segment.id,
            sequence=segment.sequence,
            page_number=segment.page_number,
            section=segment.section,
            segment_type=segment.segment_type,
            source_start=0,
            source_end=len(segment.text),
            document_start=segment.character_start,
            document_end=segment.character_end,
            exact_text=segment.text,
        )
        if key in blocks and blocks[key] != value:
            raise EvidencePackageError("SOURCE_ID_COLLISION", "Different physical source spans share a source ID")
        blocks[key] = value
        return key

    # Verify every returned source before budgeting: a small limit cannot hide a bad source.
    for position, hit in enumerate(response.hits, 1):

        def reject():
            raise EvidencePackageError(
                "INVALID_HIT_SOURCE", "Source differs from scoped originals", input_position=position
            )

        original = originals.get(hit.segment_id)
        if (
            original is None
            or (hit.document_id, hit.document_version_id) != (stored_document_id, version.id)
            or hit.source_text != original.text
            or any(
                getattr(hit, name) != getattr(original, name)
                for name in ("sequence", "page_number", "section", "character_start", "character_end")
            )
            or hit.rank < 1
            or hit.score < 0
        ):
            reject()
        tokens = {(normalize_token(m[0]), m.start(), m.end()) for m in WORDS.finditer(original.text)}
        if not hit.matches:
            reject()
        for match in hit.matches:
            if (
                (match.term, match.source_start, match.source_end) not in tokens
                or match.term not in response.terms
                or original.text[match.source_start : match.source_end] != match.source_excerpt
                or match.document_start != original.character_start + match.source_start
                or match.document_end != original.character_start + match.source_end
                or match.source_id != source_id(original.id, match.source_start, match.source_end, match.source_excerpt)
            ):
                reject()
        context_ids = []
        for context in hit.context_segments:
            if context.id not in originals or context != originals[context.id]:
                reject()
            context_ids.append(block(originals[context.id]))
        primary_id = block(original)
        verified_hits.append(
            SelectedHit(
                input_position=position,
                rank=hit.rank,
                score=hit.score,
                segment_id=hit.segment_id,
                primary_source_id=primary_id,
                context_source_ids=context_ids,
                matches=[
                    EvidenceMatch(
                        **{**m.model_dump(), "source_id": primary_id, "original_search_source_id": m.source_id}
                    )
                    for m in hit.matches
                ],
            )
        )

    provenance = SearchProvenance(
        document_id=stored_document_id,
        document_version_id=version.id,
        query=response.query,
        terms=response.terms,
        search_mode=response.search_mode,
        retrieval_version=response.retrieval_version,
        limit=response.limit,
        total_hits=response.total_hits,
        returned_hit_count=len(response.hits),
        not_returned_by_search_count=response.total_hits - len(response.hits),
        has_more=response.has_more,
        response_sha256=hashlib.sha256(canonical_json(response.model_dump(mode="json"))).hexdigest(),
    )
    original_hits = [OriginalHit.model_validate(h.model_dump()) for h in verified_hits]

    def materialize(selected: list[SelectedHit]) -> EvidenceTransfer:
        positions = {h.input_position for h in selected}
        sources = {}
        for h in selected:
            for key in (h.primary_source_id, *h.context_source_ids):
                sources.setdefault(key, blocks[key])
        omitted = [OmittedHit(**h.model_dump()) for h in original_hits if h.input_position not in positions]
        status = (
            "NO_SEARCH_HITS"
            if not original_hits
            else "NO_HITS_FIT"
            if not selected
            else "PARTIAL_TRANSFER"
            if omitted
            else "ALL_RETURNED_HITS_INCLUDED"
        )
        package = EvidencePackage(
            max_bytes=max_bytes,
            status=status,
            search=provenance,
            original_hits=original_hits,
            selected_hits=selected,
            omitted_hits=omitted,
            sources=list(sources.values()),
        )
        return EvidenceTransfer(serialize_package(package))

    selected = []
    for hit in verified_hits:
        trial = materialize([*selected, hit])
        if trial.byte_size <= max_bytes:
            selected.append(hit)
    result = materialize(selected)
    if result.byte_size > max_bytes:
        raise EvidencePackageError("METADATA_EXCEEDS_BYTE_LIMIT", "Even the complete omission ledger cannot fit")
    return result
