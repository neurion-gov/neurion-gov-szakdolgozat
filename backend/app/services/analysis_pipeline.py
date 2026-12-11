import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Protocol

from pydantic import ValidationError
from sqlalchemy.orm import Session, selectinload

from app.ai.base import AIProvider, AIProviderError, StructuredGenerateResult
from app.ai.factory import create_ai_provider
from app.ai.schemas import (
    SourceCitationOutput,
    SourceElementReferenceOutput,
    SourceQuoteOutput,
    output_schema_version_for_prompt,
)
from app.core.config import Settings, get_settings
from app.models.document import AICall, AnalysisRun, Document, DocumentVersion, ExtractedSegment, Fact
from app.services.audit import record_audit_event
from app.services.document_service import DocumentNotFoundError, latest_version
from app.services.quote_resolution import resolve_quote
from app.services.source_catalog import source_catalog_audit, source_elements

RUN_STATUS_PENDING = "PENDING"
RUN_STATUS_RUNNING = "RUNNING"
RUN_STATUS_SUCCEEDED = "SUCCEEDED"
RUN_STATUS_SUCCEEDED_WITH_WARNINGS = "SUCCEEDED_WITH_WARNINGS"
RUN_STATUS_FAILED = "FAILED"


class AnalysisErrorType(Protocol):
    def __call__(self, error_code: str, user_message: str, *, status_code: int = 400) -> Exception: ...


class AnalysisPipelineError(Exception):
    def __init__(self, error_code: str, user_message: str, *, status_code: int = 400) -> None:
        super().__init__(user_message)
        self.error_code = error_code
        self.user_message = user_message
        self.status_code = status_code


@dataclass(frozen=True)
class SegmentBatch:
    sequence: int
    segments: list[ExtractedSegment]


@dataclass(frozen=True)
class VerifiedCitation:
    segment_id: str
    page_number: int | None
    section: str | None
    source_start: int
    source_end: int
    source_excerpt: str
    resolution_method: str = "LEGACY_EXACT_OFFSETS"

    @property
    def identity(self) -> tuple[str, int, int]:
        return (self.segment_id, self.source_start, self.source_end)


@dataclass(frozen=True)
class ReadyDocument:
    settings: Settings
    document: Document
    version: DocumentVersion


@dataclass(frozen=True)
class AnalysisContext:
    settings: Settings
    document: Document
    version: DocumentVersion
    provider: AIProvider
    analysis_run: AnalysisRun
    started_at: datetime
    failure_event_type: str


def get_ready_document_for_analysis(
    db: Session,
    *,
    document_id: str,
    error_type: AnalysisErrorType,
    needs_ocr_message: str,
    not_processed_message: str,
    empty_content_message: str,
    require_nonblank_text: bool = False,
) -> ReadyDocument:
    settings = get_settings()
    document = get_document_for_analysis(db, document_id)
    version = latest_version(document)
    if version is None:
        raise error_type(
            "document_content_missing",
            "A dokumentumhoz nem található kinyert tartalom.",
            status_code=404,
        )
    if document.extraction_status == "needs_ocr" or version.extraction_status == "needs_ocr":
        raise error_type("document_needs_ocr", needs_ocr_message)
    if document.extraction_status != "processed" or version.extraction_status != "processed":
        raise error_type("document_not_processed", not_processed_message)
    if not version.segments or (
        require_nonblank_text and not any(segment.text.strip() for segment in version.segments)
    ):
        raise error_type("empty_extracted_content", empty_content_message)
    return ReadyDocument(settings=settings, document=document, version=version)


def begin_analysis_run(
    db: Session,
    ready: ReadyDocument,
    *,
    analysis_type: str,
    workflow_version: str,
    prompt_version: str,
    started_event_type: str,
    failure_event_type: str,
    provider_factory: Callable[[Settings], AIProvider] = create_ai_provider,
) -> AnalysisContext:
    provider = provider_factory(ready.settings)
    started_at = utc_now()
    snapshot = build_settings_snapshot(
        ready=ready, provider=provider, workflow_version=workflow_version, prompt_version=prompt_version
    )
    if analysis_type in {"GAP_ANALYSIS", "CONSISTENCY_ANALYSIS", "FINANCIAL_REVIEW"}:
        prior = latest_usable_fact_analysis(db, document_id=ready.document.id, document_version_id=ready.version.id)
        if prior is not None:
            evidence = (prior.settings_snapshot or {}).get("fact_evidence_validation", {})
            snapshot["fact_input"] = {
                "analysis_run_id": prior.id,
                "status": prior.status,
                "partial": prior.status == RUN_STATUS_SUCCEEDED_WITH_WARNINGS,
                "policy_version": evidence.get("policy_version"),
                "rejected_citation_count": evidence.get("rejected_citation_count", prior.invalid_citation_count),
                "rejected_candidate_count": evidence.get("rejected_candidate_count", 0),
                "semantic_support_verified": False,
            }
    analysis_run = AnalysisRun(
        document_id=ready.document.id,
        document_version_id=ready.version.id,
        analysis_type=analysis_type,
        status=RUN_STATUS_RUNNING,
        provider=provider.provider_name,
        model=provider.model_name,
        workflow_version=workflow_version,
        prompt_version=prompt_version,
        output_schema_version=output_schema_version_for_prompt(prompt_version),
        settings_snapshot=snapshot,
        started_at=started_at,
    )
    db.add(analysis_run)
    db.flush()
    record_audit_event(
        db,
        event_type=started_event_type,
        status=RUN_STATUS_RUNNING,
        document_id=ready.document.id,
        message=f"analysis_id={analysis_run.id}; provider={provider.provider_name}; model={provider.model_name}",
    )
    return AnalysisContext(
        settings=ready.settings,
        document=ready.document,
        version=ready.version,
        provider=provider,
        analysis_run=analysis_run,
        started_at=started_at,
        failure_event_type=failure_event_type,
    )


def run_provider_call(
    db: Session,
    context: AnalysisContext,
    *,
    system_instruction: str,
    user_input: str,
    prompt_version: str,
    batch_sequence: int,
    error_type: AnalysisErrorType,
) -> StructuredGenerateResult:
    ai_call = AICall(
        analysis_run_id=context.analysis_run.id,
        provider=context.provider.provider_name,
        model=context.provider.model_name,
        prompt_version=prompt_version,
        batch_sequence=batch_sequence,
        started_at=utc_now(),
        status=RUN_STATUS_RUNNING,
    )
    db.add(ai_call)
    db.flush()
    call_started = time.perf_counter()

    try:
        result = context.provider.structured_generate(
            system_instruction=system_instruction,
            user_input=user_input,
            prompt_version=prompt_version,
        )
    except AIProviderError as exc:
        complete_ai_call_failure(ai_call, call_started, exc)
        fail_analysis_run(context.analysis_run, context.started_at, exc.error_code, exc.user_message)
        record_audit_event(
            db,
            event_type=context.failure_event_type,
            status=RUN_STATUS_FAILED,
            document_id=context.document.id,
            message=f"analysis_id={context.analysis_run.id}; error_code={exc.error_code}",
        )
        db.commit()
        raise error_type(exc.error_code, exc.user_message, status_code=502) from exc
    except ValidationError as exc:
        complete_ai_call_failure(ai_call, call_started, exc)
        fail_analysis_run(
            context.analysis_run,
            context.started_at,
            "schema_validation_failed",
            "Az AI válasza nem felelt meg a várt strukturált sémának.",
        )
        record_audit_event(
            db,
            event_type=context.failure_event_type,
            status=RUN_STATUS_FAILED,
            document_id=context.document.id,
            message=f"analysis_id={context.analysis_run.id}; error_code=schema_validation_failed",
        )
        db.commit()
        raise error_type(
            "schema_validation_failed",
            "Az AI válasza nem felelt meg a várt strukturált sémának.",
            status_code=502,
        ) from exc

    complete_ai_call_success(ai_call, call_started, result.usage)
    return result


def fail_schema_mismatch(
    db: Session,
    context: AnalysisContext,
    *,
    error_type: AnalysisErrorType,
    user_message: str,
) -> None:
    fail_analysis_run(context.analysis_run, context.started_at, "schema_validation_failed", user_message)
    record_audit_event(
        db,
        event_type=context.failure_event_type,
        status=RUN_STATUS_FAILED,
        document_id=context.document.id,
        message=f"analysis_id={context.analysis_run.id}; error_code=schema_validation_failed",
    )
    db.commit()
    raise error_type("schema_validation_failed", user_message, status_code=502)


def complete_analysis_run(
    db: Session,
    context: AnalysisContext,
    *,
    completed_event_type: str,
    result_count_field: str,
    result_count: int,
    result_message_key: str,
    valid_citation_count: int,
    invalid_citation_count: int,
    completion_status: str | None = None,
) -> None:
    status = completion_status or RUN_STATUS_SUCCEEDED
    if status not in {RUN_STATUS_SUCCEEDED, RUN_STATUS_SUCCEEDED_WITH_WARNINGS}:
        raise ValueError("Unsupported completion status")
    if (context.analysis_run.settings_snapshot or {}).get("fact_input", {}).get("partial"):
        status = RUN_STATUS_SUCCEEDED_WITH_WARNINGS
    context.analysis_run.status = status
    context.analysis_run.completed_at = utc_now()
    context.analysis_run.duration_ms = duration_ms(context.started_at)
    setattr(context.analysis_run, result_count_field, result_count)
    context.analysis_run.valid_citation_count = valid_citation_count
    context.analysis_run.invalid_citation_count = invalid_citation_count
    record_audit_event(
        db,
        event_type=completed_event_type,
        status=status,
        document_id=context.document.id,
        message=(
            f"analysis_id={context.analysis_run.id}; {result_message_key}={result_count}; "
            f"invalid_citations={invalid_citation_count}"
        ),
    )
    db.commit()


def latest_usable_fact_analysis(db: Session, *, document_id: str, document_version_id: str) -> AnalysisRun | None:
    runs = (
        db.query(AnalysisRun)
        .options(selectinload(AnalysisRun.facts).selectinload(Fact.citations))
        .filter(
            AnalysisRun.document_id == document_id,
            AnalysisRun.document_version_id == document_version_id,
            AnalysisRun.analysis_type == "FACT_EXTRACTION",
            AnalysisRun.status.in_((RUN_STATUS_SUCCEEDED, RUN_STATUS_SUCCEEDED_WITH_WARNINGS)),
        )
        .order_by(AnalysisRun.started_at.desc())
    )
    for run in runs:
        if run.status == RUN_STATUS_SUCCEEDED:
            return run
        evidence = (run.settings_snapshot or {}).get("fact_evidence_validation", {})
        if (
            evidence.get("result") == "PARTIAL"
            and evidence.get("downstream_use") == "ALLOWED_WITH_WARNINGS"
            and evidence.get("saved_fact_count") == len(run.facts)
            and run.facts
            and all(f.status == "DRAFT" and f.citations for f in run.facts)
        ):
            return run
    return None


def get_document_for_analysis(db: Session, document_id: str) -> Document:
    document = (
        db.query(Document)
        .options(selectinload(Document.versions).selectinload(DocumentVersion.segments))
        .filter(Document.id == document_id)
        .one_or_none()
    )
    if document is None:
        raise DocumentNotFoundError
    return document


def build_settings_snapshot(
    *,
    ready: ReadyDocument,
    provider: AIProvider,
    workflow_version: str,
    prompt_version: str,
) -> dict:
    return {
        **(
            {"source_catalog": source_catalog_audit(ready.version.segments)}
            if prompt_version in ("fact_extraction_v3", "financial_review_v6")
            else {}
        ),
        "workflow_version": workflow_version,
        "prompt_version": prompt_version,
        "output_schema_version": output_schema_version_for_prompt(prompt_version),
        "provider": provider.provider_name,
        "model": provider.model_name,
        "supports_structured_output": provider.supports_structured_output,
        "generation_options": getattr(provider, "generation_options", None),
        "citation_resolution_version": "source_elements_v1"
        if prompt_version in ("fact_extraction_v3", "financial_review_v6")
        else "quote_anchor_v1"
        if prompt_version in ("fact_extraction_v2", "financial_review_v3", "financial_review_v4", "financial_review_v5")
        else "legacy_offsets",
        "ai_request_timeout_seconds": ready.settings.ai_request_timeout_seconds,
        "fact_extraction_batch_max_characters": ready.settings.fact_extraction_batch_max_characters,
        "document_sha256": ready.document.sha256,
        "document_version": ready.version.version,
        "document_version_id": ready.version.id,
        "parser_name": ready.version.parser_name,
        "parser_version": ready.version.parser_version,
    }


def build_segment_batches(segments: list[ExtractedSegment], max_characters: int) -> list[SegmentBatch]:
    batches: list[SegmentBatch] = []
    current: list[ExtractedSegment] = []
    current_size = 0
    sequence = 1
    for segment in sorted(segments, key=lambda item: item.sequence):
        segment_size = len(segment.text)
        if current and current_size + segment_size > max_characters:
            batches.append(SegmentBatch(sequence=sequence, segments=current))
            sequence += 1
            current = []
            current_size = 0
        current.append(segment)
        current_size += segment_size
    if current:
        batches.append(SegmentBatch(sequence=sequence, segments=current))
    return batches


def render_segments(segments: list[ExtractedSegment]) -> str:
    rendered: list[str] = []
    for segment in segments:
        rendered.append(f"SEGMENT {segment.id}")
        rendered.append(f"PAGE {segment.page_number if segment.page_number is not None else '-'}")
        rendered.append(f"SECTION {segment.section if segment.section else '-'}")
        rendered.append("TEXT:")
        rendered.append(segment.text)
    return "\n".join(rendered)


def verify_citation(
    citation: SourceCitationOutput | SourceQuoteOutput | SourceElementReferenceOutput,
    *,
    document_version_id: str,
    segments_by_id: dict[str, ExtractedSegment],
) -> VerifiedCitation | None:
    if isinstance(citation, SourceElementReferenceOutput):
        element = source_elements(segments_by_id.values()).get(citation.source_id)
        if element is None:
            return None
        segment = segments_by_id[element.segment_id]
        if segment.document_version_id != document_version_id:
            return None
        if segment.text[element.source_start : element.source_end] != element.source_excerpt:
            return None
        return VerifiedCitation(
            segment.id,
            segment.page_number,
            segment.section,
            element.source_start,
            element.source_end,
            element.source_excerpt,
            "CATALOG_EXACT_SOURCE_ID",
        )
    segment = segments_by_id.get(citation.segment_id)
    if segment is None:
        return None
    if segment.document_version_id != document_version_id:
        return None
    if isinstance(citation, SourceQuoteOutput):
        match = resolve_quote(segment.text, citation.source_excerpt)
        if match is None:
            return None
        # Final evidence is always copied from the immutable original source.
        return VerifiedCitation(
            segment_id=segment.id,
            page_number=segment.page_number,
            section=segment.section,
            source_start=match.start,
            source_end=match.end,
            source_excerpt=segment.text[match.start : match.end],
            resolution_method=match.method,
        )
    if citation.page_number != segment.page_number:
        return None
    if citation.section != segment.section:
        return None
    if citation.source_start < 0 or citation.source_end <= citation.source_start:
        return None
    if citation.source_end > len(segment.text):
        return None
    source_excerpt = segment.text[citation.source_start : citation.source_end]
    if source_excerpt != citation.source_excerpt:
        return None
    return VerifiedCitation(
        segment_id=segment.id,
        page_number=segment.page_number,
        section=segment.section,
        source_start=citation.source_start,
        source_end=citation.source_end,
        source_excerpt=source_excerpt,
    )


def complete_ai_call_success(ai_call: AICall, started: float, usage) -> None:
    ai_call.status = RUN_STATUS_SUCCEEDED
    ai_call.completed_at = utc_now()
    ai_call.latency_ms = int((time.perf_counter() - started) * 1000)
    ai_call.input_tokens = usage.input_tokens
    ai_call.output_tokens = usage.output_tokens
    ai_call.total_tokens = usage.total_tokens
    ai_call.estimated_cost = usage.estimated_cost


def complete_ai_call_failure(ai_call: AICall, started: float, exc: Exception) -> None:
    ai_call.status = RUN_STATUS_FAILED
    ai_call.completed_at = utc_now()
    ai_call.latency_ms = int((time.perf_counter() - started) * 1000)
    ai_call.error_code = getattr(exc, "error_code", "provider_error")
    ai_call.error_message = "Az AI hívás sikertelen volt."


def fail_analysis_run(analysis_run: AnalysisRun, started_at: datetime, error_code: str, error_message: str) -> None:
    analysis_run.status = RUN_STATUS_FAILED
    analysis_run.completed_at = utc_now()
    analysis_run.duration_ms = duration_ms(started_at)
    analysis_run.error_code = error_code
    analysis_run.error_message = error_message


def duration_ms(started_at: datetime) -> int:
    return int((utc_now() - started_at).total_seconds() * 1000)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
