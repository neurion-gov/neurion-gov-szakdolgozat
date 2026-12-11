"""Shared lexical scoring over a frozen manual case scope. No model or inference."""

import hashlib
import json
import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.case_package import CasePackage, CasePackageMember
from app.models.case_package_search import CasePackageSearch
from app.models.document import Document, DocumentVersion, utc_now
from app.schemas.case_package_search import (
    CaseSearchHit,
    CaseSearchMember,
    CaseSearchRequest,
    CaseSearchResult,
    CaseSearchSource,
)
from app.schemas.document import ExtractedSegmentResponse
from app.schemas.question_search import QuestionSearchPlan
from app.services.audit import record_audit_event
from app.services.case_packages import CasePackageError
from app.services.question_search import validate_question_plan
from app.services.source_catalog import source_id
from app.services.source_retrieval import (
    RETRIEVAL_VERSIONS,
    RetrievalError,
    query_terms,
    scoped_version,
    search_segments,
)

logger = logging.getLogger(__name__)


def scope_digest(name: str, revision: int, members: list[CaseSearchMember]) -> str:
    payload = {
        "package_name": name,
        "package_revision": revision,
        "members": [m.model_dump(mode="json", exclude={"matched_segment_count"}) for m in members],
    }
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def search_case_package(
    db: Session, *, package_id: str, body: CaseSearchRequest, question_plan: QuestionSearchPlan | None = None
) -> CaseSearchResult:
    if question_plan is not None:
        validate_question_plan(question_plan, query=body.query, search_mode=body.search_mode, limit=body.limit)
    terms = query_terms(body.query)
    # All assembly mutations lock this same row before changing its membership.
    package = db.scalar(select(CasePackage).where(CasePackage.id == package_id).with_for_update())
    if package is None:
        raise CasePackageError(404, "Az ügycsomag nem található.")
    if db.get(CasePackageSearch, str(body.request_id)) is not None:
        raise CasePackageError(409, "Ez a keresésazonosító már felhasznált. Nem indult új keresés.")
    name, revision = package.name, package.revision
    captured = utc_now()
    rows = db.execute(
        select(CasePackageMember, DocumentVersion, Document)
        .outerjoin(DocumentVersion, CasePackageMember.document_version_id == DocumentVersion.id)
        .outerjoin(Document, DocumentVersion.document_id == Document.id)
        .where(CasePackageMember.case_package_id == package_id)
        .order_by(CasePackageMember.id)
    ).all()
    members, candidates, total_hits = [], [], 0
    for member, version, document in rows:
        scope = CaseSearchMember(
            member_id=member.id,
            document_id=version.document_id if version else None,
            document_version_id=member.document_version_id,
            original_filename=document.original_filename if document else None,
            version=version.version if version else None,
            extraction_status=version.extraction_status if version else None,
            role=member.role,
            origin=member.origin,
        )
        members.append(scope)
        if version is None or document is None:
            scope.error_code = "SCOPE_NOT_FOUND"
            scope.message = "A hozzárendelt iratverzió nem érhető el; nem helyettesítettük másik verzióval."
            continue
        try:
            checked = scoped_version(db, document_id=document.id, document_version_id=version.id)
            if not checked.segments or not any(s.text.strip() for s in checked.segments):
                raise RetrievalError("NO_EXTRACTED_SEGMENTS", "Nincs kereshető kinyert szöveg ebben a verzióban.", 409)
            response = search_segments(
                db,
                document_id=document.id,
                document_version_id=version.id,
                query=body.query,
                limit=body.limit,
                search_mode=body.search_mode,
            )
        except RetrievalError as exc:
            scope.error_code, scope.message = exc.code, exc.message
            continue
        scope.status = "SEARCHED"
        scope.searched_segment_count = len(checked.segments)
        scope.matched_segment_count = response.total_hits
        total_hits += response.total_hits
        candidates.extend(
            CaseSearchHit(
                **hit.model_dump(),
                member_id=member.id,
                original_filename=document.original_filename,
                version=version.version,
                role=member.role,
                role_origin=member.origin,
            )
            for hit in response.hits
        )
    # Local top-limit lists suffice for the same global limit, including this tie rule.
    candidates.sort(
        key=lambda hit: (-hit.score, hit.document_id, hit.document_version_id, hit.sequence, hit.segment_id)
    )
    hits = candidates[: body.limit]
    for rank, hit in enumerate(hits, 1):
        hit.rank = rank
    searched = sum(m.status == "SEARCHED" for m in members)
    scope_status = (
        "EMPTY_PACKAGE"
        if not members
        else "NO_SEARCHABLE_SOURCES"
        if not searched
        else "PARTIAL_SCOPE"
        if searched < len(members)
        else "COMPLETE_SCOPE"
    )
    outcome = (
        scope_status
        if scope_status in ("EMPTY_PACKAGE", "NO_SEARCHABLE_SOURCES")
        else "MATCHES"
        if hits
        else "NO_MATCH_IN_QUERY"
    )
    # SQLite does not implement FOR UPDATE: reject a concurrently changed assembly,
    # rather than silently mixing revisions or retrying with a different scope.
    current_revision = db.scalar(select(CasePackage.revision).where(CasePackage.id == package_id))
    if current_revision != revision:
        raise CasePackageError(
            409, "Az ügycsomag a keresés közben megváltozott; nem mentettünk kevert hatókörű eredményt."
        )
    result = CaseSearchResult(
        id=str(body.request_id),
        case_package_id=package_id,
        package_name=name,
        package_revision=revision,
        created_at=captured,
        query=body.query,
        terms=terms,
        search_mode=body.search_mode,
        retrieval_version=RETRIEVAL_VERSIONS[body.search_mode],
        scope_sha256=scope_digest(name, revision, members),
        members=members,
        scope_status=scope_status,
        outcome=outcome,
        searched_version_count=searched,
        searched_segment_count=sum(m.searched_segment_count for m in members),
        total_hits=total_hits,
        limit=body.limit,
        has_more=total_hits > body.limit,
        hits=hits,
        question_plan=question_plan,
    )
    db.add(
        CasePackageSearch(
            id=result.id, case_package_id=package_id, created_at=captured, payload=result.model_dump(mode="json")
        )
    )
    record_audit_event(
        db,
        event_type="case_package_search_completed",
        status=result.scope_status,
        context={
            "case_package_id": package_id,
            "search_id": result.id,
            "package_revision": revision,
            "scope_sha256": result.scope_sha256,
            "searched_version_count": searched,
            "total_hits": total_hits,
            "search_mode": result.search_mode,
            "retrieval_version": result.retrieval_version,
            "question_plan_version": question_plan.version if question_plan else None,
            "question_plan_sha256": question_plan.plan_sha256 if question_plan else None,
        },
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise CasePackageError(409, "Ez a keresésazonosító már felhasznált; nem mentettünk második eredményt.") from exc
    logger.info(
        "case_package_search_completed",
        extra={
            "search_id": result.id,
            "scope_sha256": result.scope_sha256,
            "package_retrieval_version": result.package_retrieval_version,
            "search_mode": result.search_mode,
        },
    )
    return result


def get_search(db: Session, *, package_id: str, search_id: str) -> CaseSearchResult:
    row = db.scalar(
        select(CasePackageSearch).where(
            CasePackageSearch.id == search_id, CasePackageSearch.case_package_id == package_id
        )
    )
    if row is None:
        raise CasePackageError(404, "Ez a mentett keresés nem ehhez az ügycsomaghoz tartozik.")
    result = CaseSearchResult.model_validate(row.payload)
    if result.question_plan is not None:
        try:
            validate_question_plan(
                result.question_plan, query=result.query, search_mode=result.search_mode, limit=result.limit
            )
        except RetrievalError as exc:
            raise CasePackageError(exc.status_code, exc.message) from exc
    if (
        result.id != row.id
        or result.case_package_id != row.case_package_id
        or result.scope_sha256 != scope_digest(result.package_name, result.package_revision, result.members)
    ):
        raise CasePackageError(409, "A mentett keresés hatóköre nem következetes.")
    return result


def open_search_source(db: Session, *, package_id: str, search_id: str, segment_id: str) -> CaseSearchSource:
    result = get_search(db, package_id=package_id, search_id=search_id)
    hit = next((h for h in result.hits if h.segment_id == segment_id), None)
    if hit is None:
        raise CasePackageError(404, "Ez a forráshely nem szerepelt a keresés átadott találataiban.")
    if not any(
        m.member_id == hit.member_id
        and m.status == "SEARCHED"
        and m.document_id == hit.document_id
        and m.document_version_id == hit.document_version_id
        for m in result.members
    ):
        raise CasePackageError(409, "A találat nem a rögzített hatókörhöz tartozik.")
    try:
        version = scoped_version(db, document_id=hit.document_id, document_version_id=hit.document_version_id)
    except RetrievalError as exc:
        raise CasePackageError(exc.status_code, exc.message) from exc
    current = {s.id: ExtractedSegmentResponse.model_validate(s) for s in version.segments}
    for snapshot in hit.context_segments:
        if snapshot.id not in current or snapshot != current[snapshot.id]:
            raise CasePackageError(
                409, "A forrás megváltozott vagy nem a mentett verzióhoz tartozik. Nem helyettesítettük."
            )
    primary = next((s for s in hit.context_segments if s.id == hit.segment_id), None)
    if primary is None or (primary.text, primary.character_start, primary.character_end) != (
        hit.source_text,
        hit.character_start,
        hit.character_end,
    ):
        raise CasePackageError(409, "A mentett találat és az eredeti forráshely eltér.")
    for match in hit.matches:
        if not 0 <= match.source_start < match.source_end <= len(primary.text) or (
            primary.text[match.source_start : match.source_end] != match.source_excerpt
            or match.document_start != primary.character_start + match.source_start
            or match.document_end != primary.character_start + match.source_end
            or match.source_id != source_id(primary.id, match.source_start, match.source_end, match.source_excerpt)
        ):
            raise CasePackageError(409, "A keresőszó eredeti forrástartománya nem következetes.")
    return CaseSearchSource(
        search_id=result.id,
        case_package_id=package_id,
        document_id=hit.document_id,
        document_version_id=hit.document_version_id,
        original_filename=hit.original_filename,
        version=hit.version,
        role=hit.role,
        primary=primary,
        context_segments=[s for s in hit.context_segments if s.id != primary.id],
    )
