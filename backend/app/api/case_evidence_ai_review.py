"""Separate explicit mock/live reviews; no client-supplied sources, profile or certificate."""

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.evidence_sessions import local_access
from app.db.session import get_db
from app.schemas.case_evidence_ai_review import (
    AIReviewRequest,
    CaseAIReviewContext,
    CaseAIReviewRecord,
    OllamaAIReviewRequest,
    OpenAIAIReviewRequest,
)
from app.services.case_evidence_ai_review import (
    bound_result,
    load_review_profile,
    read_review,
    review_context,
    run_ollama_review,
    run_openai_review,
    run_review,
)
from app.services.evidence_openai import get_openai_transport, profile_status

router = APIRouter(prefix="/api/case-packages", tags=["case-evidence-ai-review"], dependencies=[Depends(local_access)])


@router.get("/{package_id}/evidence-sessions/{session_id}/ai-reviews", response_model=CaseAIReviewContext)
def context(package_id: UUID, session_id: UUID):
    return review_context(str(package_id), str(session_id))


@router.post("/{package_id}/evidence-sessions/{session_id}/ai-reviews", response_model=CaseAIReviewRecord)
def create(package_id: UUID, session_id: UUID, body: AIReviewRequest, db: Session = Depends(get_db)):
    return run_review(db, str(package_id), str(session_id), body)


@router.post("/{package_id}/evidence-sessions/{session_id}/ai-reviews/ollama", response_model=CaseAIReviewRecord)
def create_local(package_id: UUID, session_id: UUID, body: OllamaAIReviewRequest, db: Session = Depends(get_db)):
    return run_ollama_review(db, str(package_id), str(session_id), body)


@router.get("/{package_id}/evidence-sessions/{session_id}/ai-reviews/openai-profile")
def cloud_profile(package_id: UUID, session_id: UUID):
    bound_result(str(package_id), str(session_id))
    return profile_status(profile_loader=load_review_profile)


@router.post("/{package_id}/evidence-sessions/{session_id}/ai-reviews/openai", response_model=CaseAIReviewRecord)
def create_cloud(
    package_id: UUID,
    session_id: UUID,
    body: OpenAIAIReviewRequest,
    db: Session = Depends(get_db),
    transport=Depends(get_openai_transport),
):
    return run_openai_review(db, str(package_id), str(session_id), body, transport=transport)


@router.get("/{package_id}/evidence-sessions/{session_id}/ai-reviews/{review_id}", response_model=CaseAIReviewRecord)
def read(package_id: UUID, session_id: UUID, review_id: UUID):
    return read_review(str(package_id), str(session_id), str(review_id))
