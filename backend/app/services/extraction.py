import warnings
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

import docx

from app.services.file_validation import RTF_REJECTION_MESSAGE, decode_text_content, looks_like_rtf


@dataclass(frozen=True)
class ExtractedSegmentData:
    sequence: int
    page_number: int | None
    section: str | None
    segment_type: str
    text: str
    character_start: int
    character_end: int


@dataclass(frozen=True)
class ExtractionResult:
    extraction_status: str
    page_count: int | None
    character_count: int
    parser_name: str
    parser_version: str
    extraction_duration_ms: int
    segments: list[ExtractedSegmentData]
    error_message: str | None = None


def extract_document_text(
    *,
    path: Path,
    document_type: str,
    min_pdf_text_characters: int,
    max_document_pages: int,
    max_extracted_text_characters: int,
) -> ExtractionResult:
    started = perf_counter()
    try:
        if document_type == "pdf":
            result = extract_pdf(path, min_pdf_text_characters, max_document_pages, max_extracted_text_characters)
        elif document_type == "docx":
            result = extract_docx(path, max_extracted_text_characters)
        elif document_type == "txt":
            result = extract_txt(path, max_extracted_text_characters)
        else:
            raise ValueError("Unsupported document type")
    except Exception as exc:
        duration_ms = int((perf_counter() - started) * 1000)
        parser_name = parser_name_for(document_type)
        parser_version = parser_version_for(document_type)
        return ExtractionResult(
            extraction_status="failed",
            page_count=None,
            character_count=0,
            parser_name=parser_name,
            parser_version=parser_version,
            extraction_duration_ms=duration_ms,
            segments=[],
            error_message=f"A dokumentum feldolgozása sikertelen: {exc.__class__.__name__}",
        )

    duration_ms = int((perf_counter() - started) * 1000)
    return ExtractionResult(
        extraction_status=result.extraction_status,
        page_count=result.page_count,
        character_count=result.character_count,
        parser_name=result.parser_name,
        parser_version=result.parser_version,
        extraction_duration_ms=duration_ms,
        segments=result.segments,
        error_message=result.error_message,
    )


def extract_pdf(
    path: Path,
    min_pdf_text_characters: int,
    max_document_pages: int,
    max_extracted_text_characters: int,
) -> ExtractionResult:
    pymupdf = import_pymupdf()
    segments: list[ExtractedSegmentData] = []
    cursor = 0

    with pymupdf.open(path) as document:
        page_count = document.page_count
        if page_count > max_document_pages:
            return failed_extraction(
                document_type="pdf",
                error_message=f"A dokumentum oldalszáma meghaladja a megengedett limitet: {max_document_pages}.",
            )
        for page_index, page in enumerate(document, start=1):
            text = page.get_text("text").strip()
            if not text:
                continue
            segment = build_segment(
                sequence=len(segments) + 1,
                page_number=page_index,
                section=f"{page_index}. oldal",
                segment_type="page",
                text=text,
                cursor=cursor,
            )
            segments.append(segment)
            cursor = segment.character_end + 1
            if cursor > max_extracted_text_characters:
                return failed_extraction(
                    document_type="pdf",
                    page_count=page_count,
                    error_message=(
                        "A dokumentumból kinyert szöveg hossza meghaladja a megengedett limitet: "
                        f"{max_extracted_text_characters} karakter."
                    ),
                )

    character_count = sum(len(segment.text) for segment in segments)
    extraction_status = "processed"
    error_message = None
    if character_count < min_pdf_text_characters:
        extraction_status = "needs_ocr"
        error_message = "A dokumentumból nem nyerhető ki elegendő gépi szöveg. OCR-feldolgozás szükséges."

    return ExtractionResult(
        extraction_status=extraction_status,
        page_count=page_count,
        character_count=character_count,
        parser_name="PyMuPDF",
        parser_version=pymupdf.__version__,
        extraction_duration_ms=0,
        segments=segments,
        error_message=error_message,
    )


def extract_docx(path: Path, max_extracted_text_characters: int) -> ExtractionResult:
    document = docx.Document(path)
    segments: list[ExtractedSegmentData] = []
    cursor = 0

    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style_name = paragraph.style.name if paragraph.style is not None else ""
        segment_type = "heading" if style_name.lower().startswith("heading") else "paragraph"
        segment = build_segment(
            sequence=len(segments) + 1,
            page_number=None,
            section=style_name or None,
            segment_type=segment_type,
            text=text,
            cursor=cursor,
        )
        segments.append(segment)
        cursor = segment.character_end + 1
        if cursor > max_extracted_text_characters:
            return failed_extraction(
                document_type="docx",
                error_message=(
                    "A dokumentumból kinyert szöveg hossza meghaladja a megengedett limitet: "
                    f"{max_extracted_text_characters} karakter."
                ),
            )

    for table_index, table in enumerate(document.tables, start=1):
        rows: list[str] = []
        for row in table.rows:
            row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
            if row_text:
                rows.append(row_text)
        text = "\n".join(rows).strip()
        if not text:
            continue
        segment = build_segment(
            sequence=len(segments) + 1,
            page_number=None,
            section=f"{table_index}. táblázat",
            segment_type="table",
            text=text,
            cursor=cursor,
        )
        segments.append(segment)
        cursor = segment.character_end + 1
        if cursor > max_extracted_text_characters:
            return failed_extraction(
                document_type="docx",
                error_message=(
                    "A dokumentumból kinyert szöveg hossza meghaladja a megengedett limitet: "
                    f"{max_extracted_text_characters} karakter."
                ),
            )

    return ExtractionResult(
        extraction_status="processed",
        page_count=None,
        character_count=sum(len(segment.text) for segment in segments),
        parser_name="python-docx",
        parser_version=docx.__version__,
        extraction_duration_ms=0,
        segments=segments,
    )


def extract_txt(path: Path, max_extracted_text_characters: int) -> ExtractionResult:
    text = decode_text_content(path.read_bytes())
    if text is None:
        raise ValueError("A TXT dokumentum nem olvasható támogatott Unicode karakterkódolással.")
    if looks_like_rtf(text):
        raise ValueError(RTF_REJECTION_MESSAGE)
    text = text.strip()
    if len(text) > max_extracted_text_characters:
        return failed_extraction(
            document_type="txt",
            error_message=(
                "A dokumentumból kinyert szöveg hossza meghaladja a megengedett limitet: "
                f"{max_extracted_text_characters} karakter."
            ),
        )

    segments = []
    if text:
        segments.append(
            build_segment(
                sequence=1,
                page_number=None,
                section=None,
                segment_type="text",
                text=text,
                cursor=0,
            )
        )

    return ExtractionResult(
        extraction_status="processed",
        page_count=None,
        character_count=len(text),
        parser_name="utf-8-text",
        parser_version="1",
        extraction_duration_ms=0,
        segments=segments,
    )


def failed_extraction(
    *,
    document_type: str,
    error_message: str,
    page_count: int | None = None,
) -> ExtractionResult:
    return ExtractionResult(
        extraction_status="failed",
        page_count=page_count,
        character_count=0,
        parser_name=parser_name_for(document_type),
        parser_version=parser_version_for(document_type),
        extraction_duration_ms=0,
        segments=[],
        error_message=error_message,
    )


def build_segment(
    *,
    sequence: int,
    page_number: int | None,
    section: str | None,
    segment_type: str,
    text: str,
    cursor: int,
) -> ExtractedSegmentData:
    return ExtractedSegmentData(
        sequence=sequence,
        page_number=page_number,
        section=section,
        segment_type=segment_type,
        text=text,
        character_start=cursor,
        character_end=cursor + len(text),
    )


def parser_name_for(document_type: str) -> str:
    return {
        "pdf": "PyMuPDF",
        "docx": "python-docx",
        "txt": "utf-8-text",
    }.get(document_type, "unknown")


def parser_version_for(document_type: str) -> str:
    if document_type == "pdf":
        return import_pymupdf().__version__
    if document_type == "docx":
        return docx.__version__
    if document_type == "txt":
        return "1"
    return "unknown"


def import_pymupdf():
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message=r"builtin type SwigPy(Packed|Object) has no __module__ attribute",
            category=DeprecationWarning,
        )
        warnings.filterwarnings(
            "ignore",
            message=r"builtin type swigvarlink has no __module__ attribute",
            category=DeprecationWarning,
        )
        import pymupdf

    return pymupdf
