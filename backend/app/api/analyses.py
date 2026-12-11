from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.analysis import (
    AnalysisRunResponse,
    ConsistencyFindingResponse,
    FactResponse,
    FinancialItemResponse,
    GapFindingResponse,
)
from app.services.consistency_analysis import (
    ConsistencyAnalysisError,
    get_consistency_findings_for_analysis,
)
from app.services.fact_analysis import FactAnalysisError, get_analysis_run, get_facts_for_analysis
from app.services.financial_review import FinancialReviewError, get_financial_items_for_analysis
from app.services.gap_analysis import GapAnalysisError, get_gaps_for_analysis

router = APIRouter(prefix="/api/analyses", tags=["analyses"])


@router.get("/{analysis_id}", response_model=AnalysisRunResponse)
def read_analysis(analysis_id: str, db: Session = Depends(get_db)) -> AnalysisRunResponse:
    try:
        analysis = get_analysis_run(db, analysis_id)
    except FactAnalysisError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.user_message) from exc
    return AnalysisRunResponse.model_validate(analysis)


@router.get("/{analysis_id}/facts", response_model=list[FactResponse])
def read_analysis_facts(analysis_id: str, db: Session = Depends(get_db)) -> list[FactResponse]:
    try:
        facts = get_facts_for_analysis(db, analysis_id)
    except FactAnalysisError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.user_message) from exc
    return [FactResponse.model_validate(fact) for fact in facts]


@router.get("/{analysis_id}/gaps", response_model=list[GapFindingResponse])
def read_analysis_gaps(analysis_id: str, db: Session = Depends(get_db)) -> list[GapFindingResponse]:
    try:
        gaps = get_gaps_for_analysis(db, analysis_id)
    except GapAnalysisError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.user_message) from exc
    return [GapFindingResponse.model_validate(gap) for gap in gaps]


@router.get("/{analysis_id}/consistency-findings", response_model=list[ConsistencyFindingResponse])
def read_analysis_consistency_findings(
    analysis_id: str,
    db: Session = Depends(get_db),
) -> list[ConsistencyFindingResponse]:
    try:
        findings = get_consistency_findings_for_analysis(db, analysis_id)
    except ConsistencyAnalysisError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.user_message) from exc
    return [ConsistencyFindingResponse.model_validate(finding) for finding in findings]


@router.get("/{analysis_id}/financial-items", response_model=list[FinancialItemResponse])
def read_analysis_financial_items(analysis_id: str, db: Session = Depends(get_db)) -> list[FinancialItemResponse]:
    try:
        items = get_financial_items_for_analysis(db, analysis_id)
    except FinancialReviewError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.user_message) from exc
    return [FinancialItemResponse.model_validate(item) for item in items]
