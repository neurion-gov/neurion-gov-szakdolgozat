from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.document import DocumentContentResponse
from app.schemas.retrieval import SearchMode, SegmentSearchResponse
from app.services.source_retrieval import RetrievalError, scoped_version, search_segments

router = APIRouter(prefix="/api/documents", tags=["source-retrieval"])


@router.get("/{document_id}/versions/{document_version_id}/search", response_model=SegmentSearchResponse)
def search_document_version(
    document_id: UUID,
    document_version_id: UUID,
    q: str = Query(min_length=1, max_length=200),
    limit: int = Query(default=10, ge=1, le=20),
    search_mode: SearchMode = Query(default="all_terms"),
    db: Session = Depends(get_db),
) -> SegmentSearchResponse:
    try:
        return search_segments(
            db,
            document_id=str(document_id),
            document_version_id=str(document_version_id),
            query=q,
            limit=limit,
            search_mode=search_mode,
        )
    except RetrievalError as exc:
        raise HTTPException(exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc


@router.get("/{document_id}/versions/{document_version_id}/content", response_model=DocumentContentResponse)
def read_version_content(
    document_id: UUID, document_version_id: UUID, db: Session = Depends(get_db)
) -> DocumentContentResponse:
    try:
        version = scoped_version(db, document_id=str(document_id), document_version_id=str(document_version_id))
    except RetrievalError as exc:
        raise HTTPException(exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc
    return DocumentContentResponse(
        document_id=version.document_id,
        document_version_id=version.id,
        extraction_status=version.extraction_status,
        page_count=version.page_count,
        character_count=version.character_count,
        segments=version.segments,
    )
