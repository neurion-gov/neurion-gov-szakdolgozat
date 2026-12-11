from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.evidence_sessions import local_access
from app.db.session import get_db
from app.models.case_package_search import CasePackageSearch
from app.schemas.case_package_search import CaseSearchRequest, CaseSearchResult, CaseSearchSource, CaseSearchSummary
from app.schemas.question_search import QuestionPlanInput, QuestionPlanResponse, QuestionSearchRequest
from app.services.case_package_search import get_search, open_search_source, search_case_package
from app.services.case_packages import get_package
from app.services.question_search import prepare_question
from app.services.source_retrieval import RetrievalError

router = APIRouter(prefix="/api/case-packages", tags=["case-package-search"], dependencies=[Depends(local_access)])


@router.post("/{package_id}/search-plan", response_model=QuestionPlanResponse)
def preview_question_plan(package_id: UUID, body: QuestionPlanInput, db: Session = Depends(get_db)):
    get_package(db, str(package_id))
    return QuestionPlanResponse(case_package_id=str(package_id), plan=prepare_question(body))


@router.post("/{package_id}/question-searches", response_model=CaseSearchResult, status_code=201)
def create_question_search(package_id: UUID, body: QuestionSearchRequest, db: Session = Depends(get_db)):
    get_package(db, str(package_id))
    plan = prepare_question(body)
    if plan.status != "READY":
        raise HTTPException(
            422,
            detail={
                "code": "QUESTION_NEEDS_CLARIFICATION",
                "message": " ".join(plan.messages),
                "plan": plan.model_dump(mode="json"),
            },
        )
    try:
        return search_case_package(
            db,
            package_id=str(package_id),
            question_plan=plan,
            body=CaseSearchRequest(
                request_id=body.request_id, query=plan.effective_query, search_mode=body.search_mode, limit=body.limit
            ),
        )
    except RetrievalError as exc:
        raise HTTPException(exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc


@router.post("/{package_id}/searches", response_model=CaseSearchResult, status_code=201)
def create_search(package_id: UUID, body: CaseSearchRequest, db: Session = Depends(get_db)):
    try:
        return search_case_package(db, package_id=str(package_id), body=body)
    except RetrievalError as exc:
        raise HTTPException(exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc


@router.get("/{package_id}/searches", response_model=list[CaseSearchSummary])
def list_searches(
    package_id: UUID, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0), db: Session = Depends(get_db)
):
    rows = db.scalars(
        select(CasePackageSearch)
        .where(CasePackageSearch.case_package_id == str(package_id))
        .order_by(CasePackageSearch.created_at.desc(), CasePackageSearch.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return [CaseSearchSummary.model_validate(row.payload) for row in rows]


@router.get("/{package_id}/searches/{search_id}", response_model=CaseSearchResult)
def read_search(package_id: UUID, search_id: UUID, db: Session = Depends(get_db)):
    return get_search(db, package_id=str(package_id), search_id=str(search_id))


@router.get("/{package_id}/searches/{search_id}/hits/{segment_id}/source", response_model=CaseSearchSource)
def read_source(package_id: UUID, search_id: UUID, segment_id: UUID, db: Session = Depends(get_db)):
    return open_search_source(db, package_id=str(package_id), search_id=str(search_id), segment_id=str(segment_id))
