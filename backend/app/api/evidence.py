"""Explicit mock-only HTTP entry; no provider selection or capability from clients."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.ai.evidence_mock_request import MockContextProfile
from app.ai.mock_provider import MockProvider
from app.db.session import get_db
from app.models.document import AnalysisRun
from app.schemas.analysis import AnalysisRunResponse
from app.schemas.evidence_analysis import EvidenceAnalysisRequest, MockEvidenceAnalysisResponse
from app.services.evidence_analysis import analyze_retrieved_evidence
from app.services.source_retrieval import RetrievalError, search_segments

router = APIRouter(prefix="/api/documents", tags=["mock-evidence-analysis"])

# Server-owned budgets. Environment and HTTP input cannot select a live provider.
MAX_PACKAGE_BYTES = 20_000
MOCK_PROFILE = MockContextProfile()


@router.post(
    "/{document_id}/versions/{document_version_id}/evidence-analysis",
    response_model=MockEvidenceAnalysisResponse,
)
def create_mock_evidence_analysis(
    document_id: UUID,
    document_version_id: UUID,
    body: EvidenceAnalysisRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> MockEvidenceAnalysisResponse:
    if request.query_params:
        raise HTTPException(422, detail={"code": "UNEXPECTED_PARAMETERS", "message": "Nem támogatott paraméter."})
    scope = {"document_id": str(document_id), "document_version_id": str(document_version_id)}
    try:
        response = search_segments(db, **scope, query=body.query, search_mode=body.search_mode, limit=5)
        execution = analyze_retrieved_evidence(
            db,
            response,
            **scope,
            max_package_bytes=MAX_PACKAGE_BYTES,
            profile=MOCK_PROFILE,
            provider=MockProvider(evidence_output_units=MOCK_PROFILE.reserved_output_units),
        )
    except RetrievalError as exc:
        raise HTTPException(exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc
    run = db.get(AnalysisRun, execution.analysis_run_id)
    return MockEvidenceAnalysisResponse(
        outcome=execution.outcome,
        analysis=AnalysisRunResponse.model_validate(run),
        package=execution.transfer.package if execution.transfer else None,
    )
