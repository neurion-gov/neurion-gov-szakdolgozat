"""Local explicit case sessions; clients cannot submit trusted sources or token certificates."""

import json
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.evidence_sessions import local_access
from app.db.session import get_db
from app.schemas.case_evidence import CaseEvidenceRequest, CaseEvidenceResult
from app.services.case_evidence_analysis import read_case_evidence, run_case_evidence, storage
from app.services.case_evidence_package import build_case_evidence_package
from app.services.case_packages import get_package
from app.services.evidence_openai import get_openai_transport, profile_status
from app.services.source_retrieval import RetrievalError

router = APIRouter(prefix="/api/case-packages", tags=["case-evidence"], dependencies=[Depends(local_access)])


@router.post("/{package_id}/evidence-sessions", response_model=CaseEvidenceResult)
def create(
    package_id: UUID, body: CaseEvidenceRequest, db: Session = Depends(get_db), transport=Depends(get_openai_transport)
):
    try:
        return run_case_evidence(db, str(package_id), body, openai_transport=transport)
    except RetrievalError as exc:
        raise HTTPException(exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc


@router.get("/{package_id}/openai-analysis-profile")
def cloud_profile(package_id: UUID, db: Session = Depends(get_db)):
    get_package(db, str(package_id))
    return profile_status()


@router.get("/{package_id}/evidence-sessions")
def history(package_id: UUID):
    rows = []
    for path in sorted(storage().glob("*/result.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        raw = json.loads(path.read_bytes())
        if raw.get("case_package_id") == str(package_id):
            result = read_case_evidence(str(package_id), path.parent.name)
            rows.append(
                {
                    k: getattr(result, k)
                    for k in ("request_id", "question", "search_query", "mode", "outcome", "created_at")
                }
            )
    return rows


@router.get("/{package_id}/evidence-sessions/{session_id}", response_model=CaseEvidenceResult)
def read(package_id: UUID, session_id: UUID):
    return read_case_evidence(str(package_id), str(session_id))


@router.get("/{package_id}/evidence-sessions/{session_id}/claims/{claim_id}/sources/{source_id}")
def source(package_id: UUID, session_id: UUID, claim_id: str, source_id: str, db: Session = Depends(get_db)):
    result = read_case_evidence(str(package_id), str(session_id))
    claim = next((c for c in result.claims if c.fact_id == claim_id), None)
    cited = next((s for s in claim.source_citations if s.source_id == source_id), None) if claim else None
    if not cited or not result.package or not result.search:
        raise HTTPException(404, detail="Nem az állítás hivatkozott forrása.")
    try:
        transfer = build_case_evidence_package(
            db, package_id=str(package_id), search_id=result.search.id, max_bytes=result.package.max_bytes
        )
    except Exception as exc:
        raise HTTPException(409, detail="Az eredeti forrás már nem ellenőrizhető; nincs helyettesítés.") from exc
    if transfer.sha256 != result.package_sha256:
        raise HTTPException(409, detail="Az eredeti forrás megváltozott.")
    original = next((s for s in transfer.package.sources if s.source_id == source_id), None)
    if original != cited:
        raise HTTPException(409, detail="A hivatkozott forrás eltér.")
    return {
        "request_id": result.request_id,
        "case_package_id": str(package_id),
        "claim_id": claim_id,
        "package_sha256": transfer.sha256,
        "source": original,
        "semantic_support_verified": False,
        "status": "DRAFT",
    }
