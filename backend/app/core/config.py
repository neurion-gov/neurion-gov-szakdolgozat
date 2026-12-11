import os
from functools import lru_cache
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]


class Settings:
    def __init__(self) -> None:
        self.app_env = os.getenv("APP_ENV", "development")
        self.database_url = os.getenv(
            "DATABASE_URL",
            "sqlite:///./review.sqlite3",
        )
        self.upload_storage_dir = Path(os.getenv("UPLOAD_STORAGE_DIR", str(BACKEND_ROOT / "uploads")))
        self.max_upload_bytes = int(os.getenv("MAX_UPLOAD_BYTES", str(25 * 1024 * 1024)))
        self.max_document_pages = int(os.getenv("MAX_DOCUMENT_PAGES", "200"))
        self.max_extracted_text_characters = int(os.getenv("MAX_EXTRACTED_TEXT_CHARACTERS", "200000"))
        self.min_pdf_text_characters = int(os.getenv("MIN_PDF_TEXT_CHARACTERS", "20"))
        self.cors_allowed_origins = parse_csv_env(
            os.getenv(
                "CORS_ALLOWED_ORIGINS",
                "http://localhost:3000,http://127.0.0.1:3000",
            )
        )
        self.ai_provider = os.getenv("AI_PROVIDER", "mock").strip().lower()
        self.openai_api_key = os.getenv("OPENAI_API_KEY", "")
        self.openai_model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
        self.ollama_base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
        self.ollama_model = os.getenv("OLLAMA_MODEL", "llama3.1")
        self.ai_request_timeout_seconds = float(os.getenv("AI_REQUEST_TIMEOUT_SECONDS", "30"))
        self.fact_extraction_batch_max_characters = int(os.getenv("FACT_EXTRACTION_BATCH_MAX_CHARACTERS", "4000"))
        self.ai_max_output_tokens = int(os.getenv("AI_MAX_OUTPUT_TOKENS", "6144"))
        if not 256 <= self.ai_max_output_tokens <= 16384:
            raise ValueError("AI_MAX_OUTPUT_TOKENS must be between 256 and 16384")

    @property
    def max_upload_megabytes(self) -> int:
        return self.max_upload_bytes // (1024 * 1024)


@lru_cache
def get_settings() -> Settings:
    return Settings()


def sqlalchemy_database_url(url: str) -> str:
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


def parse_csv_env(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]
