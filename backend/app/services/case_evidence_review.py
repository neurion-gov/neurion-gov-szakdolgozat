"""Append-only local review revisions, bound to one unchanged case session."""

import fcntl
import hashlib
from pathlib import Path

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.document import utc_now
from app.schemas.case_evidence import CaseSourceBlock
from app.schemas.case_evidence_review import (
    CaseHumanReviewContext,
    CaseHumanReviewRecord,
    ReviewBinding,
    ReviewSaveRequest,
)
from app.services.case_evidence_analysis import read_case_evidence, storage
from app.services.case_evidence_package import build_case_evidence_package
from app.services.evidence_local import save
from app.services.evidence_package import canonical_json
from app.services.source_catalog import source_elements
from app.services.source_retrieval import RetrievalError, scoped_version


def _load(package_id, session_id):
    result = read_case_evidence(package_id, session_id)
    digest = hashlib.sha256((storage() / session_id / "result.json").read_bytes()).hexdigest()
    binding = ReviewBinding(
        case_package_id=package_id,
        session_id=session_id,
        result_sha256=digest,
        package_sha256=result.package_sha256,
        scope_sha256=result.search.scope_sha256 if result.search else None,
        members=result.search.members if result.search else [],
    )
    return result, binding


def _folder(session_id) -> Path:
    return get_settings().upload_storage_dir / "case-evidence-reviews" / session_id


def _records(binding):
    records = []
    previous = None
    for index, path in enumerate(sorted(_folder(binding.session_id).glob("*.json")), 1):
        try:
            raw = path.read_bytes()
            record = CaseHumanReviewRecord.model_validate_json(raw)
            if (
                path.name != f"{index:08d}.json"
                or record.revision != index
                or record.binding != binding
                or record.previous_record_sha256 != previous
                or record.submission_id in {r.submission_id for r in records}
            ):
                raise ValueError("Review history differs from the bound session")
            claims = {c.fact_id for c in read_case_evidence(binding.case_package_id, binding.session_id).claims}
            if any(r.fact_id not in claims for r in record.review.claim_reviews):
                raise ValueError("Foreign claim in saved review")
            if set(record.addition_sources) != {str(a.addition_id) for a in record.review.human_additions}:
                raise ValueError("Missing addition evidence")
            for addition in record.review.human_additions:
                refs = record.addition_sources[str(addition.addition_id)]
                if [(s.source_id, s.document_version_id) for s in refs] != [
                    (r.source_id, str(r.document_version_id)) for r in addition.source_references
                ]:
                    raise ValueError("Addition source mismatch")
                if any(
                    not any(
                        s.document_id == m.document_id and s.document_version_id == m.document_version_id
                        for m in binding.members
                    )
                    for s in refs
                ):
                    raise ValueError("Addition outside frozen versions")
            records.append(record)
            previous = hashlib.sha256(raw).hexdigest()
        except (ValidationError, ValueError) as exc:
            raise HTTPException(409, detail="A mentett értékelési előzmény eltér vagy sérült.") from exc
    return records


def review_context(package_id, session_id):
    result, binding = _load(package_id, session_id)
    return CaseHumanReviewContext(result=result, binding=binding, records=_records(binding))


def _verify_package(db, result):
    if not result.package or not result.search:
        raise HTTPException(409, detail="A próbához nincs rögzített forráshatókör.")
    try:
        checked = build_case_evidence_package(
            db, package_id=result.case_package_id, search_id=result.search.id, max_bytes=result.package.max_bytes
        )
        if checked.sha256 != result.package_sha256:
            raise ValueError("Changed original package")
    except Exception as exc:
        raise HTTPException(409, detail="Az eredeti csomagforrás már nem ellenőrizhető; nincs helyettesítés.") from exc


def source_options(db: Session, result, version_id):
    member = (
        next((m for m in result.search.members if m.document_version_id == version_id), None) if result.search else None
    )
    if member is None or not member.document_id:
        raise HTTPException(404, detail="A verzió nem a próba rögzített hatóköréhez tartozik.")
    _verify_package(db, result)
    try:
        version = scoped_version(db, document_id=member.document_id, document_version_id=version_id)
    except RetrievalError as exc:
        raise HTTPException(
            409, detail="A rögzített iratverzió nem elérhető; nincs újabb verziós helyettesítés."
        ) from exc
    segments = {s.id: s for s in version.segments}
    sources = {s.source_id: s for s in result.package.sources if s.document_version_id == version_id}
    for key, element in source_elements(version.segments).items():
        segment = segments[element.segment_id]
        source = CaseSourceBlock(
            source_id=key,
            document_id=member.document_id,
            document_version_id=version_id,
            member_id=member.member_id,
            original_filename=member.original_filename,
            version=member.version,
            role=member.role,
            role_origin="manual_local_user",
            segment_id=element.segment_id,
            page_number=element.page_number,
            section=element.section,
            segment_type=segment.segment_type,
            sequence=segment.sequence,
            source_start=element.source_start,
            source_end=element.source_end,
            document_start=segment.character_start + element.source_start,
            document_end=segment.character_start + element.source_end,
            exact_text=element.source_excerpt,
        )
        if key in sources and sources[key] != source:
            raise HTTPException(409, detail="A forrásazonosság eltér.")
        sources[key] = source
    return sorted(sources.values(), key=lambda s: (s.sequence, s.source_start, s.source_end, s.source_id))


def save_review(db: Session, package_id: str, session_id: str, body: ReviewSaveRequest):
    result, binding = _load(package_id, session_id)
    if body.expected_result_sha256 != binding.result_sha256:
        raise HTTPException(409, detail="Másik vagy megváltozott modellválaszhoz tartozó értékelés.")
    if any(entry.fact_id not in {c.fact_id for c in result.claims} for entry in body.review.claim_reviews):
        raise HTTPException(422, detail="Idegen állításazonosító.")
    addition_sources, catalogs = {}, {}
    for addition in body.review.human_additions:
        resolved = []
        for reference in addition.source_references:
            version_id = str(reference.document_version_id)
            if version_id not in catalogs:
                catalogs[version_id] = {s.source_id: s for s in source_options(db, result, version_id)}
            source = catalogs[version_id].get(reference.source_id)
            if source is None:
                raise HTTPException(422, detail="A hivatkozás nem a próba adott iratverziójának pontos forrása.")
            resolved.append(source)
        addition_sources[str(addition.addition_id)] = resolved
    request_sha = hashlib.sha256(canonical_json(body.model_dump(mode="json"))).hexdigest()
    folder = _folder(session_id)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (folder / ".write.lock").open("a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        _, current_binding = _load(package_id, session_id)
        if current_binding != binding:
            raise HTTPException(409, detail="A próba mentés közben megváltozott.")
        records = _records(binding)
        existing = next((record for record in records if record.submission_id == body.submission_id), None)
        if existing:
            if existing.request_sha256 != request_sha:
                raise HTTPException(409, detail="Az indításazonosító eltérő értékeléshez már felhasznált.")
            return existing
        if body.base_revision != len(records):
            raise HTTPException(
                409, detail="Újabb értékelési változat létezik. Töltse be a legutóbbit; nem írtuk felül."
            )
        previous = folder / f"{len(records):08d}.json" if records else None
        record = CaseHumanReviewRecord(
            submission_id=body.submission_id,
            revision=len(records) + 1,
            binding=binding,
            recorded_at=utc_now(),
            reviewer_id=None,
            request_sha256=request_sha,
            previous_record_sha256=hashlib.sha256(previous.read_bytes()).hexdigest() if previous else None,
            review=body.review,
            addition_sources=addition_sources,
        )
        save(folder / f"{record.revision:08d}.json", record.model_dump(mode="json"))
        return record
