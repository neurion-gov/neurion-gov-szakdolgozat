"""Compose already verified, physically distinct source blocks under one exact byte limit."""

import hashlib
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.schemas.case_evidence import (
    CaseEvidencePackage,
    CaseOmittedHit,
    CaseOriginalHit,
    CaseSearchProvenance,
    CaseSelectedHit,
    CaseSourceBlock,
)
from app.schemas.retrieval import SegmentSearchHit, SegmentSearchResponse
from app.services.case_package_search import get_search
from app.services.evidence_package import EvidencePackageError, build_evidence_package, canonical_json


@dataclass(frozen=True)
class CaseEvidenceTransfer:
    payload: bytes

    @property
    def package(self) -> CaseEvidencePackage:
        return CaseEvidencePackage.model_validate_json(self.payload)

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.payload).hexdigest()

    @property
    def byte_size(self) -> int:
        return len(self.payload)


def build_case_evidence_package(
    db: Session, *, package_id: str, search_id: str, max_bytes: int
) -> CaseEvidenceTransfer:
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 1:
        raise EvidencePackageError("INVALID_BYTE_LIMIT", "Positive integer byte limit required")
    response = get_search(db, package_id=package_id, search_id=search_id)
    blocks = {}
    verified = []
    # This is a source-verification adapter for each saved hit, NOT another search.
    # Validate all returned hits before budgeting, including those later omitted.
    for position, hit in enumerate(response.hits, 1):
        member = next((m for m in response.members if m.member_id == hit.member_id), None)
        if member is None or (
            member.status != "SEARCHED"
            or member.document_id != hit.document_id
            or member.document_version_id != hit.document_version_id
            or member.role != hit.role
            or member.version != hit.version
            or member.original_filename != hit.original_filename
        ):
            raise EvidencePackageError("RESPONSE_SCOPE_MISMATCH", "Hit is outside the frozen membership")
        subset = SegmentSearchResponse(
            document_id=hit.document_id,
            document_version_id=hit.document_version_id,
            query=response.query,
            terms=response.terms,
            search_mode=response.search_mode,
            retrieval_version=response.retrieval_version,
            total_hits=1,
            limit=1,
            has_more=False,
            outcome="MATCHES",
            hits=[SegmentSearchHit.model_validate(hit.model_dump())],
        )
        checked = build_evidence_package(
            db, subset, document_id=hit.document_id, document_version_id=hit.document_version_id, max_bytes=2**63 - 1
        ).package
        if checked.omitted_hits or len(checked.selected_hits) != 1:
            raise EvidencePackageError("SOURCE_VERIFICATION_FAILED", "Saved hit did not pass the shared verifier")
        for block in checked.sources:
            value = CaseSourceBlock(
                **block.model_dump(),
                member_id=hit.member_id,
                original_filename=hit.original_filename,
                version=hit.version,
                role=hit.role,
                role_origin=hit.role_origin,
            )
            if value.source_id in blocks and blocks[value.source_id] != value:
                raise EvidencePackageError("SOURCE_ID_COLLISION", "Different physical source ranges share an ID")
            blocks[value.source_id] = value
        verified.append(
            CaseSelectedHit(
                **{**checked.selected_hits[0].model_dump(), "input_position": position, "rank": hit.rank},
                **{
                    k: getattr(hit, k)
                    for k in ("member_id", "document_id", "document_version_id", "original_filename", "version", "role")
                },
            )
        )
    originals = [CaseOriginalHit.model_validate(h.model_dump()) for h in verified]
    provenance = CaseSearchProvenance(
        **{
            k: getattr(response, k)
            for k in (
                "case_package_id",
                "package_name",
                "package_revision",
                "scope_sha256",
                "members",
                "scope_status",
                "searched_version_count",
                "searched_segment_count",
                "query",
                "terms",
                "search_mode",
                "retrieval_version",
                "package_retrieval_version",
                "limit",
                "total_hits",
                "has_more",
            )
        },
        search_id=response.id,
        returned_hit_count=len(response.hits),
        not_returned_by_search_count=response.total_hits - len(response.hits),
        response_sha256=hashlib.sha256(canonical_json(response.model_dump(mode="json"))).hexdigest(),
    )

    def materialize(selected: list[CaseSelectedHit]):
        included = {h.input_position for h in selected}
        sources = {}
        for hit in selected:
            for key in (hit.primary_source_id, *hit.context_source_ids):
                sources.setdefault(key, blocks[key])
        omitted = [CaseOmittedHit(**h.model_dump()) for h in originals if h.input_position not in included]
        status = (
            "NO_SEARCH_HITS"
            if not originals
            else "NO_HITS_FIT"
            if not selected
            else "PARTIAL_TRANSFER"
            if omitted
            else "ALL_RETURNED_HITS_INCLUDED"
        )
        package = CaseEvidencePackage(
            max_bytes=max_bytes,
            status=status,
            search=provenance,
            original_hits=originals,
            selected_hits=selected,
            omitted_hits=omitted,
            sources=list(sources.values()),
        )
        return CaseEvidenceTransfer(canonical_json(package.model_dump(mode="json")))

    selected = []
    for hit in verified:
        if materialize([*selected, hit]).byte_size <= max_bytes:
            selected.append(hit)
    result = materialize(selected)
    if result.byte_size > max_bytes:
        raise EvidencePackageError("METADATA_EXCEEDS_BYTE_LIMIT", "Even scope and omission metadata cannot fit")
    return result
