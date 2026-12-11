from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.session import get_db
from app.models.document import Document
from app.schemas.analysis import AnalysisRunResponse
from app.schemas.document import (
    DocumentContentResponse,
    DocumentResponse,
    DocumentVersionSummary,
)
from app.schemas.evidence_analysis import DocumentChoice
from app.services.consistency_analysis import ConsistencyAnalysisError, start_consistency_analysis
from app.services.document_service import (
    DocumentNotFoundError,
    create_document_from_upload,
    get_document,
    latest_version,
)
from app.services.fact_analysis import FactAnalysisError, start_fact_analysis
from app.services.financial_review import FinancialReviewError, start_financial_review
from app.services.gap_analysis import GapAnalysisError, start_gap_analysis

router = APIRouter(prefix="/api/documents", tags=["documents"])


@router.get("", response_model=list[DocumentChoice])
def list_documents(
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[DocumentChoice]:
    # Same local-prototype access model as read_document; this is not user authorization.
    documents = db.scalars(
        select(Document)
        .options(selectinload(Document.versions))
        .order_by(Document.uploaded_at.desc(), Document.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return [
        DocumentChoice(
            id=document.id,
            original_filename=document.original_filename,
            versions=[
                DocumentVersionSummary.model_validate(version)
                for version in sorted(document.versions, key=lambda item: (item.version, item.id), reverse=True)
            ],
        )
        for document in documents
    ]


@router.post("", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(file: UploadFile, db: Session = Depends(get_db)) -> DocumentResponse:
    content = await file.read()
    document = create_document_from_upload(
        db,
        original_filename=file.filename or "",
        declared_mime_type=file.content_type,
        content=content,
    )
    return document_response(document)


@router.get("/{document_id}", response_model=DocumentResponse)
def read_document(document_id: str, db: Session = Depends(get_db)) -> DocumentResponse:
    try:
        document = get_document(db, document_id)
    except DocumentNotFoundError as exc:
        raise HTTPException(status_code=404, detail="A dokumentum nem található.") from exc
    return document_response(document)


@router.get("/{document_id}/versions", response_model=DocumentChoice)
def read_document_versions(document_id: str, db: Session = Depends(get_db)) -> DocumentChoice:
    try:
        document = get_document(db, document_id)
    except DocumentNotFoundError as exc:
        raise HTTPException(status_code=404, detail="A dokumentum nem található.") from exc
    return DocumentChoice(
        id=document.id,
        original_filename=document.original_filename,
        versions=[
            DocumentVersionSummary.model_validate(version)
            for version in sorted(document.versions, key=lambda item: (item.version, item.id), reverse=True)
        ],
    )


@router.get("/{document_id}/content", response_model=DocumentContentResponse)
def read_document_content(document_id: str, db: Session = Depends(get_db)) -> DocumentContentResponse:
    try:
        document = get_document(db, document_id)
    except DocumentNotFoundError as exc:
        raise HTTPException(status_code=404, detail="A dokumentum nem található.") from exc

    version = latest_version(document)
    if version is None:
        raise HTTPException(status_code=404, detail="A dokumentumhoz nem található kinyert tartalom.")

    return DocumentContentResponse(
        document_id=document.id,
        document_version_id=version.id,
        extraction_status=version.extraction_status,
        page_count=version.page_count,
        character_count=version.character_count,
        segments=version.segments,
    )


@router.post("/{document_id}/fact-analysis", response_model=AnalysisRunResponse)
def create_fact_analysis(document_id: str, db: Session = Depends(get_db)) -> AnalysisRunResponse:
    try:
        analysis = start_fact_analysis(db, document_id=document_id)
    except DocumentNotFoundError as exc:
        raise HTTPException(status_code=404, detail="A dokumentum nem található.") from exc
    except FactAnalysisError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.user_message) from exc
    return AnalysisRunResponse.model_validate(analysis)


@router.post("/{document_id}/gap-analysis", response_model=AnalysisRunResponse)
def create_gap_analysis(document_id: str, db: Session = Depends(get_db)) -> AnalysisRunResponse:
    try:
        analysis = start_gap_analysis(db, document_id=document_id)
    except DocumentNotFoundError as exc:
        raise HTTPException(status_code=404, detail="A dokumentum nem található.") from exc
    except GapAnalysisError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.user_message) from exc
    return AnalysisRunResponse.model_validate(analysis)


@router.post("/{document_id}/consistency-analysis", response_model=AnalysisRunResponse)
def create_consistency_analysis(document_id: str, db: Session = Depends(get_db)) -> AnalysisRunResponse:
    try:
        analysis = start_consistency_analysis(db, document_id=document_id)
    except DocumentNotFoundError as exc:
        raise HTTPException(status_code=404, detail="A dokumentum nem található.") from exc
    except ConsistencyAnalysisError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.user_message) from exc
    return AnalysisRunResponse.model_validate(analysis)


@router.post("/{document_id}/financial-review", response_model=AnalysisRunResponse)
def create_financial_review(document_id: str, db: Session = Depends(get_db)) -> AnalysisRunResponse:
    try:
        analysis = start_financial_review(db, document_id=document_id)
    except DocumentNotFoundError as exc:
        raise HTTPException(status_code=404, detail="A dokumentum nem található.") from exc
    except FinancialReviewError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.user_message) from exc
    return AnalysisRunResponse.model_validate(analysis)


def document_response(document) -> DocumentResponse:
    version = latest_version(document)
    return DocumentResponse(
        id=document.id,
        original_filename=document.original_filename,
        document_type=document.document_type,
        mime_type=document.mime_type,
        file_size=document.file_size,
        sha256=document.sha256,
        storage_key=document.storage_key,
        uploaded_at=document.uploaded_at,
        processing_status=document.processing_status,
        extraction_status=document.extraction_status,
        page_count=document.page_count,
        character_count=document.character_count,
        version=document.version,
        source_type=document.source_type,
        latest_version=DocumentVersionSummary.model_validate(version) if version else None,
    )
