import io
from dataclasses import dataclass
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException, status

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt"}
RTF_REJECTION_MESSAGE = "A fájl tartalma RTF-formátumúnak tűnik. Kérjük, mentse DOCX vagy egyszerű TXT formátumban."
ALLOWED_DECLARED_MIME_TYPES = {
    "pdf": {"application/pdf", "application/octet-stream"},
    "docx": {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/octet-stream",
    },
    "txt": {"text/plain", "text/txt", "application/octet-stream"},
}


@dataclass(frozen=True)
class DetectedFileType:
    document_type: str
    mime_type: str
    extension: str


def validate_upload(
    *,
    filename: str | None,
    declared_mime_type: str | None,
    content: bytes,
    max_upload_bytes: int,
    max_upload_megabytes: int,
) -> DetectedFileType:
    original_name = filename or ""
    extension = Path(original_name).suffix.lower()

    if not original_name or extension not in SUPPORTED_EXTENSIONS:
        raise_upload_error(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "Nem támogatott fájltípus. Támogatott formátumok: PDF, DOCX, TXT.",
        )

    if not content:
        raise_upload_error(status.HTTP_400_BAD_REQUEST, "A feltöltött fájl üres.")

    if len(content) > max_upload_bytes:
        raise_upload_error(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"A fájl túl nagy. Maximális fájlméret: {max_upload_megabytes} MB.",
        )

    detected = detect_file_type(content)
    if detected is None:
        raise_upload_error(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "Nem támogatott vagy nem felismerhető fájlformátum.",
        )
    validate_declared_mime_type(declared_mime_type, detected)

    if detected.extension != extension:
        raise_upload_error(
            status.HTTP_400_BAD_REQUEST,
            "A fájl kiterjesztése és tényleges tartalma nem egyezik.",
        )

    return detected


def detect_file_type(content: bytes) -> DetectedFileType | None:
    if content.startswith(b"%PDF-"):
        return DetectedFileType("pdf", "application/pdf", ".pdf")

    if content.startswith(b"PK"):
        try:
            with ZipFile(io.BytesIO(content)) as archive:
                names = set(archive.namelist())
        except BadZipFile:
            return DetectedFileType(
                "docx",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ".docx",
            )
        if "word/document.xml" in names:
            return DetectedFileType(
                "docx",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ".docx",
            )
        return None

    text = decode_text_content(content)
    if text is None:
        return None
    if looks_like_rtf(text):
        raise_upload_error(status.HTTP_400_BAD_REQUEST, RTF_REJECTION_MESSAGE)
    return DetectedFileType("txt", "text/plain", ".txt")


def validate_declared_mime_type(declared_mime_type: str | None, detected: DetectedFileType) -> None:
    if not declared_mime_type:
        return
    normalized = declared_mime_type.split(";", 1)[0].strip().lower()
    if not normalized:
        return
    if normalized not in ALLOWED_DECLARED_MIME_TYPES[detected.document_type]:
        raise_upload_error(
            status.HTTP_400_BAD_REQUEST,
            "A megadott MIME-típus és a fájl tényleges tartalma nem egyezik.",
        )


def decode_text_content(content: bytes) -> str | None:
    if b"\x00" in content and not (content.startswith(b"\xff\xfe") or content.startswith(b"\xfe\xff")):
        return None

    encodings = ["utf-8-sig"]
    if content.startswith(b"\xff\xfe") or content.startswith(b"\xfe\xff"):
        encodings.insert(0, "utf-16")

    for encoding in encodings:
        try:
            text = content.decode(encoding)
        except UnicodeDecodeError:
            continue
        if has_binary_control_characters(text):
            return None
        return text
    return None


def has_binary_control_characters(text: str) -> bool:
    allowed = {"\n", "\r", "\t", "\f"}
    control_count = sum(1 for character in text if ord(character) < 32 and character not in allowed)
    return control_count > 0


def looks_like_rtf(text: str) -> bool:
    return text.lstrip().startswith("{\\rtf")


def raise_upload_error(status_code: int, detail: str) -> None:
    raise HTTPException(status_code=status_code, detail=detail)
