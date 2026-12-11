import hashlib
import shutil
from pathlib import Path
from urllib.parse import unquote
from uuid import uuid4

from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.models.document import Document, DocumentVersion, ExtractedSegment
from app.services.audit import record_audit_event
from app.services.extraction import extract_document_text
from app.services.file_validation import validate_upload


class DocumentNotFoundError(Exception):
    pass


def create_document_from_upload(
    db: Session,
    *,
    original_filename: str,
    declared_mime_type: str | None = None,
    content: bytes,
) -> Document:
    settings = get_settings()
    detected = validate_upload(
        filename=original_filename,
        declared_mime_type=declared_mime_type,
        content=content,
        max_upload_bytes=settings.max_upload_bytes,
        max_upload_megabytes=settings.max_upload_megabytes,
    )
    document_id = str(uuid4())
    storage_key = f"documents/{document_id}/original{detected.extension}"
    storage_path = secure_storage_path(settings.upload_storage_dir, storage_key)
    storage_path.parent.mkdir(parents=True, exist_ok=True)
    storage_path.write_bytes(content)

    document = Document(
        id=document_id,
        original_filename=display_filename_from_upload(original_filename),
        document_type=detected.document_type,
        mime_type=detected.mime_type,
        file_size=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        storage_key=storage_key,
        processing_status="uploaded",
        extraction_status="pending",
        version=1,
        source_type="uploaded_file",
    )
    db.add(document)
    db.flush()
    record_audit_event(db, event_type="document_uploaded", status="uploaded", document_id=document.id)

    process_document(db, document=document, storage_path=storage_path)
    db.commit()
    return get_document(db, document.id)


def process_document(db: Session, *, document: Document, storage_path: Path) -> None:
    settings = get_settings()
    document.processing_status = "processing"
    record_audit_event(db, event_type="document_processing_started", status="processing", document_id=document.id)
    db.flush()

    extraction = extract_document_text(
        path=storage_path,
        document_type=document.document_type,
        min_pdf_text_characters=settings.min_pdf_text_characters,
        max_document_pages=settings.max_document_pages,
        max_extracted_text_characters=settings.max_extracted_text_characters,
    )
    document.extraction_status = extraction.extraction_status
    document.page_count = extraction.page_count
    document.character_count = extraction.character_count
    if extraction.extraction_status == "processed":
        document.processing_status = "processed"
    elif extraction.extraction_status == "needs_ocr":
        document.processing_status = "needs_ocr"
    else:
        document.processing_status = "failed"

    version = DocumentVersion(
        document_id=document.id,
        version=document.version,
        extraction_status=extraction.extraction_status,
        page_count=extraction.page_count,
        character_count=extraction.character_count,
        parser_name=extraction.parser_name,
        parser_version=extraction.parser_version,
        extraction_duration_ms=extraction.extraction_duration_ms,
        error_message=extraction.error_message,
    )
    db.add(version)
    db.flush()

    for segment in extraction.segments:
        db.add(
            ExtractedSegment(
                document_version_id=version.id,
                sequence=segment.sequence,
                page_number=segment.page_number,
                section=segment.section,
                segment_type=segment.segment_type,
                text=segment.text,
                character_start=segment.character_start,
                character_end=segment.character_end,
            )
        )

    if extraction.extraction_status == "processed":
        record_audit_event(
            db,
            event_type="document_processing_completed",
            status="processed",
            document_id=document.id,
        )
    elif extraction.extraction_status == "needs_ocr":
        record_audit_event(
            db,
            event_type="document_processing_needs_ocr",
            status="needs_ocr",
            document_id=document.id,
            message=extraction.error_message,
        )
    else:
        record_audit_event(
            db,
            event_type="document_processing_failed",
            status="failed",
            document_id=document.id,
            message=extraction.error_message,
        )


def get_document(db: Session, document_id: str) -> Document:
    document = (
        db.query(Document)
        .options(selectinload(Document.versions).selectinload(DocumentVersion.segments))
        .filter(Document.id == document_id)
        .one_or_none()
    )
    if document is None:
        raise DocumentNotFoundError
    return document


def latest_version(document: Document) -> DocumentVersion | None:
    if not document.versions:
        return None
    return max(document.versions, key=lambda item: item.version)


def get_document_version(db: Session, *, document_id: str, document_version_id: str) -> DocumentVersion:
    version = (
        db.query(DocumentVersion)
        .join(Document)
        .options(selectinload(DocumentVersion.segments))
        .filter(DocumentVersion.id == document_version_id, Document.id == document_id)
        .one_or_none()
    )
    if version is None:
        raise DocumentNotFoundError
    return version


def secure_storage_path(root: Path, storage_key: str) -> Path:
    root = root.resolve()
    path = (root / storage_key).resolve()
    if root not in path.parents and path != root:
        raise ValueError("Invalid storage path")
    return path


def display_filename_from_upload(filename: str) -> str:
    decoded = unquote(filename)
    normalized = decoded.replace("\\", "/")
    return Path(normalized).name


def clear_storage_for_testing(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)
