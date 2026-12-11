"""Local human-only revision endpoints. No provider or generation path."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.evidence_sessions import local_access
from app.db.session import get_db
from app.schemas.case_evidence_review import CaseHumanReviewContext, CaseHumanReviewRecord, ReviewSaveRequest
from app.services.case_evidence_analysis import read_case_evidence
from app.services.case_evidence_review import review_context, save_review, source_options
from app.services.case_review_export import export_review

router = APIRouter(
    prefix="/api/case-packages/{package_id}/evidence-sessions/{session_id}",
    tags=["case-evidence-human-review"],
    dependencies=[Depends(local_access)],
)


@router.get("/human-reviews", response_model=CaseHumanReviewContext)
def context(package_id: UUID, session_id: UUID):
    return review_context(str(package_id), str(session_id))


@router.post("/human-reviews", response_model=CaseHumanReviewRecord)
def create(package_id: UUID, session_id: UUID, body: ReviewSaveRequest, db: Session = Depends(get_db)):
    return save_review(db, str(package_id), str(session_id), body)


@router.get("/human-reviews/{revision}/export.docx")
def word_export(package_id: UUID, session_id: UUID, submission_id: UUID, revision: int = Path(ge=1)):
    content = export_review(str(package_id), str(session_id), revision, str(submission_id))
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": f'attachment; filename="case-review-{session_id}-r{revision}.docx"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/review-sources")
def sources(
    package_id: UUID,
    session_id: UUID,
    document_version_id: UUID,
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    result = read_case_evidence(str(package_id), str(session_id))
    rows = source_options(db, result, str(document_version_id))
    return {
        "case_package_id": str(package_id),
        "session_id": str(session_id),
        "document_version_id": str(document_version_id),
        "total": len(rows),
        "limit": limit,
        "offset": offset,
        "sources": rows[offset : offset + limit],
    }


@router.get("/review-sources/{source_id}")
def source(
    package_id: UUID, session_id: UUID, source_id: str, document_version_id: UUID, db: Session = Depends(get_db)
):
    result = read_case_evidence(str(package_id), str(session_id))
    found = next((s for s in source_options(db, result, str(document_version_id)) if s.source_id == source_id), None)
    if found is None:
        raise HTTPException(404, detail="A hivatkozás nem a próba rögzített verziójának forrása.")
    return {"case_package_id": str(package_id), "session_id": str(session_id), "source": found}
