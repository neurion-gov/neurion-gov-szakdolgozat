from datetime import datetime

from pydantic import BaseModel


class DocumentVersionSummary(BaseModel):
    id: str
    version: int
    extraction_status: str
    page_count: int | None
    character_count: int
    parser_name: str | None
    parser_version: str | None
    extraction_duration_ms: int | None
    error_message: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


class DocumentResponse(BaseModel):
    id: str
    original_filename: str
    document_type: str
    mime_type: str
    file_size: int
    sha256: str
    storage_key: str
    uploaded_at: datetime
    processing_status: str
    extraction_status: str
    page_count: int | None
    character_count: int
    version: int
    source_type: str
    latest_version: DocumentVersionSummary | None = None

    model_config = {"from_attributes": True}


class ExtractedSegmentResponse(BaseModel):
    id: str
    sequence: int
    page_number: int | None
    section: str | None
    segment_type: str
    text: str
    character_start: int
    character_end: int

    model_config = {"from_attributes": True}


class DocumentContentResponse(BaseModel):
    document_id: str
    document_version_id: str
    extraction_status: str
    page_count: int | None
    character_count: int
    segments: list[ExtractedSegmentResponse]
