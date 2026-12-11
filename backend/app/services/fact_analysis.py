from collections.abc import Callable
from copy import deepcopy
from dataclasses import asdict

from sqlalchemy.orm import Session, selectinload

from app.ai.base import AIProvider
from app.ai.factory import create_ai_provider
from app.ai.schemas import FactExtractionOutput, SourceElementReferenceOutput, SourceQuoteOutput, StructuredFactOutput
from app.core.config import Settings
from app.models.document import (
    AnalysisRun,
    ConsistencyFinding,
    Fact,
    FactCitation,
    FinancialFinding,
    FinancialItem,
    FinancialReviewQuestion,
    GapFinding,
)
from app.prompts.fact_extraction import PROMPT_VERSION, SYSTEM_INSTRUCTION, WORKFLOW_VERSION, build_user_prompt
from app.services.analysis_pipeline import (
    RUN_STATUS_SUCCEEDED,
    RUN_STATUS_SUCCEEDED_WITH_WARNINGS,
    AnalysisPipelineError,
    VerifiedCitation,
    begin_analysis_run,
    build_segment_batches,
    complete_analysis_run,
    fail_analysis_run,
    fail_schema_mismatch,
    get_ready_document_for_analysis,
    render_segments,
    run_provider_call,
    verify_citation,
)
from app.services.audit import record_audit_event
from app.services.decision_context import proposal_context
from app.services.quote_resolution import occurrences, whitespace_projection
from app.services.source_catalog import render_source_catalog, source_elements

FACT_EVIDENCE_POLICY_VERSION = "fact_citation_quarantine_v1"


class FactAnalysisError(AnalysisPipelineError):
    pass


def start_fact_analysis(
    db: Session,
    *,
    document_id: str,
    provider_factory: Callable[[Settings], AIProvider] | None = None,
) -> AnalysisRun:
    ready = get_ready_document_for_analysis(
        db,
        document_id=document_id,
        error_type=FactAnalysisError,
        needs_ocr_message="A dokumentum OCR-feldolgozást igényel, ezért a ténykinyerés nem indítható.",
        not_processed_message="Csak sikeresen feldolgozott dokumentumon indítható ténykinyerés.",
        empty_content_message="A dokumentumban nincs kinyert szöveg a ténykinyeréshez.",
    )
    context = begin_analysis_run(
        db,
        ready,
        analysis_type="FACT_EXTRACTION",
        workflow_version=WORKFLOW_VERSION,
        prompt_version=PROMPT_VERSION,
        started_event_type="fact_analysis_started",
        failure_event_type="fact_analysis_failed",
        provider_factory=provider_factory or create_ai_provider,
    )

    invalid_citation_count = 0
    deduped: dict[tuple[str, str], tuple[StructuredFactOutput, list[VerifiedCitation]]] = {}
    evidence = {
        "policy_version": FACT_EVIDENCE_POLICY_VERSION,
        "result": "IN_PROGRESS",
        "semantic_support_verified": False,
        "candidate_count": 0,
        "accepted_candidate_count": 0,
        "rejected_candidate_count": 0,
        "valid_citation_occurrences": 0,
        "rejected_citation_count": 0,
        "saved_fact_count": 0,
        "downstream_use": "BLOCKED_UNTIL_COMPLETED",
        "candidates": [],
    }

    for batch in build_segment_batches(context.version.segments, context.settings.fact_extraction_batch_max_characters):
        result = run_provider_call(
            db,
            context,
            system_instruction=SYSTEM_INSTRUCTION,
            user_input=build_user_prompt(
                render_segments(batch.segments), source_catalog=render_source_catalog(batch.segments)
            ),
            prompt_version=PROMPT_VERSION,
            batch_sequence=batch.sequence,
            error_type=FactAnalysisError,
        )
        if not isinstance(result.output, FactExtractionOutput):
            fail_schema_mismatch(
                db,
                context,
                error_type=FactAnalysisError,
                user_message="Az AI válasza nem ténykinyerési sémát adott vissza.",
            )

        batch_segments_by_id = {segment.id: segment for segment in batch.segments}
        for candidate_index, output_fact in enumerate(result.output.facts):
            entry = {
                "batch_sequence": batch.sequence,
                "candidate_index": candidate_index,
                "output_fact_id": output_fact.fact_id,
                "validated_candidate": output_fact.model_dump(mode="json"),
                "accepted_citations": [],
                "quarantined_citations": [],
                "stored_fact_id": None,
            }
            evidence["candidates"].append(entry)
            evidence["candidate_count"] += 1
            verified_citations = []
            for citation_index, citation in enumerate(output_fact.source_citations):
                verified = verify_citation(
                    citation,
                    document_version_id=context.version.id,
                    segments_by_id=batch_segments_by_id,
                )
                if verified is None:
                    invalid_citation_count += 1
                    evidence["rejected_citation_count"] += 1
                    entry["quarantined_citations"].append(
                        {
                            "citation_index": citation_index,
                            "provided": citation.model_dump(mode="json"),
                            "reason": citation_rejection_reason(citation, context.version.id, batch_segments_by_id),
                            "action": "EXCLUDED_NO_REPAIR_OR_RELOCATION",
                        }
                    )
                else:
                    verified_citations.append(verified)
                    evidence["valid_citation_occurrences"] += 1
                    entry["accepted_citations"].append(
                        {
                            "citation_index": citation_index,
                            "provided": citation.model_dump(mode="json"),
                            "resolved": asdict(verified),
                        }
                    )
            if not verified_citations:
                evidence["rejected_candidate_count"] += 1
                entry["disposition"] = "REJECTED_NO_VALID_CITATION"
                continue
            evidence["accepted_candidate_count"] += 1
            entry["disposition"] = "ACCEPTED_TECHNICAL_CITATIONS_ONLY"
            key = dedupe_key(output_fact)
            entry["dedupe_key"] = list(key)
            if key in deduped:
                existing_fact, existing_citations = deduped[key]
                existing_identities = {item.identity for item in existing_citations}
                existing_citations.extend(
                    citation for citation in verified_citations if citation.identity not in existing_identities
                )
                if output_fact.confidence > existing_fact.confidence:
                    deduped[key] = (output_fact, existing_citations)
            else:
                deduped[key] = (output_fact, verified_citations)
        context.analysis_run.settings_snapshot = {
            **context.analysis_run.settings_snapshot,
            "fact_evidence_validation": deepcopy(evidence),
        }

    if invalid_citation_count and not deduped:
        message = "Az AI ténykinyerési válasza érvénytelen forráshivatkozást tartalmazott; nem maradt érvényes hivatkozású tényjelölt."
        evidence.update(result="FAILED_NO_VALID_FACTS", downstream_use="BLOCKED")
        context.analysis_run.settings_snapshot = {
            **context.analysis_run.settings_snapshot,
            "fact_evidence_validation": deepcopy(evidence),
        }
        fail_analysis_run(context.analysis_run, context.started_at, "invalid_fact_evidence", message)
        context.analysis_run.invalid_citation_count = invalid_citation_count
        record_audit_event(
            db,
            event_type=context.failure_event_type,
            status="FAILED",
            document_id=context.document.id,
            message=f"analysis_id={context.analysis_run.id}; error_code=invalid_fact_evidence",
        )
        db.commit()
        raise FactAnalysisError("invalid_fact_evidence", message, status_code=502)

    for output_fact, citations in deduped.values():
        decision_context = proposal_context(citations, context.version.segments)
        statement = output_fact.statement
        if (
            decision_context
            and output_fact.category == "decision"
            and not any(word in statement.casefold() for word in ("javaslat", "javasolt", "tervezett"))
        ):
            statement = "A határozati javaslat szövege szerint: " + statement
        for entry in evidence["candidates"]:
            if entry.get("dedupe_key") == list(dedupe_key(output_fact)) and decision_context:
                entry["decision_context"] = {
                    **decision_context,
                    "raw_statement": output_fact.statement,
                    "stored_statement": statement,
                }
        fact = Fact(
            analysis_run_id=context.analysis_run.id,
            category=output_fact.category,
            statement=statement,
            normalized_value=output_fact.normalized_value,
            value_type=output_fact.value_type,
            confidence=output_fact.confidence,
            status="DRAFT",
        )
        db.add(fact)
        db.flush()
        for entry in evidence["candidates"]:
            if entry["disposition"] == "ACCEPTED_TECHNICAL_CITATIONS_ONLY":
                if entry["dedupe_key"] == list(dedupe_key(output_fact)):
                    entry["stored_fact_id"] = fact.id
        for citation in citations:
            db.add(
                FactCitation(
                    fact_id=fact.id,
                    segment_id=citation.segment_id,
                    document_id=context.document.id,
                    document_version_id=context.version.id,
                    page_number=citation.page_number,
                    section=citation.section,
                    source_start=citation.source_start,
                    source_end=citation.source_end,
                    source_excerpt=citation.source_excerpt,
                )
            )

    evidence.update(
        result="PARTIAL" if invalid_citation_count else "COMPLETE",
        saved_fact_count=len(deduped),
        downstream_use="ALLOWED_WITH_WARNINGS" if invalid_citation_count else "ALLOWED",
    )
    context.analysis_run.settings_snapshot = {
        **context.analysis_run.settings_snapshot,
        "fact_evidence_validation": deepcopy(evidence),
    }
    complete_analysis_run(
        db,
        context,
        completed_event_type="fact_analysis_completed",
        result_count_field="fact_count",
        result_count=len(deduped),
        result_message_key="facts",
        valid_citation_count=sum(len(citations) for _, citations in deduped.values()),
        invalid_citation_count=invalid_citation_count,
        completion_status=RUN_STATUS_SUCCEEDED_WITH_WARNINGS if invalid_citation_count else RUN_STATUS_SUCCEEDED,
    )

    return get_analysis_run(db, context.analysis_run.id)


def citation_rejection_reason(citation, version_id, segments):
    """Explain a rejection only; acceptance remains owned by strict verify_citation."""
    if isinstance(citation, SourceElementReferenceOutput):
        return (
            "SOURCE_ID_NOT_IN_CURRENT_CATALOG"
            if citation.source_id not in source_elements(segments.values())
            else "DOCUMENT_VERSION_MISMATCH"
        )
    segment = segments.get(citation.segment_id)
    if segment is None:
        return "SEGMENT_NOT_IN_CURRENT_BATCH"
    if segment.document_version_id != version_id:
        return "DOCUMENT_VERSION_MISMATCH"
    if isinstance(citation, SourceQuoteOutput):
        if not citation.source_excerpt.strip():
            return "EMPTY_QUOTE"
        if len(occurrences(segment.text, citation.source_excerpt)) > 1:
            return "AMBIGUOUS_QUOTE"
        normalized, _ = whitespace_projection(segment.text)
        quote, _ = whitespace_projection(citation.source_excerpt)
        if len(occurrences(normalized, quote)) > 1:
            return "AMBIGUOUS_WHITESPACE_QUOTE"
        return "QUOTE_NOT_FOUND_IN_REFERENCED_SEGMENT"
    if citation.page_number != segment.page_number or citation.section != segment.section:
        return "SOURCE_METADATA_MISMATCH"
    if (
        citation.source_start < 0
        or citation.source_end <= citation.source_start
        or citation.source_end > len(segment.text)
    ):
        return "OFFSET_RANGE_INVALID"
    return "OFFSET_QUOTE_MISMATCH"


def get_analysis_run(db: Session, analysis_id: str) -> AnalysisRun:
    analysis = (
        db.query(AnalysisRun)
        .options(
            selectinload(AnalysisRun.ai_calls),
            selectinload(AnalysisRun.facts).selectinload(Fact.citations),
            selectinload(AnalysisRun.gap_findings).selectinload(GapFinding.citations),
            selectinload(AnalysisRun.consistency_findings).selectinload(ConsistencyFinding.citations),
            selectinload(AnalysisRun.financial_items).selectinload(FinancialItem.citations),
            selectinload(AnalysisRun.financial_findings).selectinload(FinancialFinding.citations),
            selectinload(AnalysisRun.financial_review_questions).selectinload(FinancialReviewQuestion.citations),
            selectinload(AnalysisRun.human_reviews),
        )
        .filter(AnalysisRun.id == analysis_id)
        .one_or_none()
    )
    if analysis is None:
        raise FactAnalysisError("analysis_not_found", "Az elemzés nem található.", status_code=404)
    return analysis


def get_facts_for_analysis(db: Session, analysis_id: str) -> list[Fact]:
    analysis = get_analysis_run(db, analysis_id)
    return analysis.facts


def dedupe_key(fact: StructuredFactOutput) -> tuple[str, str]:
    value = fact.normalized_value or fact.statement
    return (fact.category, " ".join(value.casefold().split()))
