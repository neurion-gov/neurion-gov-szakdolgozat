from dataclasses import dataclass

from sqlalchemy.orm import Session, selectinload

from app.ai.factory import create_ai_provider
from app.ai.schemas import GapAnalysisOutput, StructuredGapOutput
from app.models.document import (
    AnalysisRun,
    Fact,
    GapFinding,
    GapFindingCitation,
)
from app.prompts.gap_analysis import PROMPT_VERSION, SYSTEM_INSTRUCTION, WORKFLOW_VERSION, build_user_prompt
from app.services.analysis_pipeline import (
    RUN_STATUS_SUCCEEDED_WITH_WARNINGS,
    AnalysisPipelineError,
    VerifiedCitation,
    begin_analysis_run,
    complete_analysis_run,
    fail_schema_mismatch,
    get_ready_document_for_analysis,
    latest_usable_fact_analysis,
    render_segments,
    run_provider_call,
    verify_citation,
)


class GapAnalysisError(AnalysisPipelineError):
    pass


@dataclass(frozen=True)
class VerifiedGap:
    output: StructuredGapOutput
    citations: list[VerifiedCitation]


def start_gap_analysis(db: Session, *, document_id: str) -> AnalysisRun:
    ready = get_ready_document_for_analysis(
        db,
        document_id=document_id,
        error_type=GapAnalysisError,
        needs_ocr_message="A dokumentum OCR-feldolgozást igényel, ezért a hiányosságvizsgálat nem indítható.",
        not_processed_message="Csak sikeresen feldolgozott dokumentumon indítható hiányosságvizsgálat.",
        empty_content_message="A dokumentumban nincs kinyert szöveg a hiányosságvizsgálathoz.",
    )

    fact_analysis = latest_completed_fact_analysis(
        db, document_id=ready.document.id, document_version_id=ready.version.id
    )
    if fact_analysis is None or not fact_analysis.facts:
        raise GapAnalysisError(
            "fact_analysis_required",
            "A hiányosságvizsgálat előtt futtasd a ténykinyerést.",
        )

    context = begin_analysis_run(
        db,
        ready,
        analysis_type="GAP_ANALYSIS",
        workflow_version=WORKFLOW_VERSION,
        prompt_version=PROMPT_VERSION,
        started_event_type="gap_analysis_started",
        failure_event_type="gap_analysis_failed",
        provider_factory=create_ai_provider,
    )

    result = run_provider_call(
        db,
        context,
        system_instruction=SYSTEM_INSTRUCTION,
        user_input=build_user_prompt(
            rendered_segments=render_segments(context.version.segments),
            rendered_facts=render_facts(fact_analysis.facts),
        ),
        prompt_version=PROMPT_VERSION,
        batch_sequence=1,
        error_type=GapAnalysisError,
    )
    if not isinstance(result.output, GapAnalysisOutput):
        fail_schema_mismatch(
            db,
            context,
            error_type=GapAnalysisError,
            user_message="Az AI válasza nem hiányosságvizsgálati sémát adott vissza.",
        )

    segments_by_id = {segment.id: segment for segment in context.version.segments}
    fact_categories = {fact.category for fact in fact_analysis.facts}
    document_text = "\n".join(segment.text for segment in context.version.segments)
    fact_ids = {fact.id for fact in fact_analysis.facts}
    invalid_citation_count = 0
    deduped: dict[tuple[str, str], VerifiedGap] = {}

    for output_gap in result.output.gaps:
        verified_citations = []
        for citation in output_gap.source_citations:
            verified = verify_citation(
                citation,
                document_version_id=context.version.id,
                segments_by_id=segments_by_id,
            )
            if verified is None:
                invalid_citation_count += 1
            else:
                verified_citations.append(verified)

        related_fact_ids = [fact_id for fact_id in output_gap.related_fact_ids if fact_id in fact_ids]
        verified_gap = output_gap.model_copy(update={"related_fact_ids": related_fact_ids})
        if not is_supported_gap(
            verified_gap,
            fact_categories=fact_categories,
            document_text=document_text,
            segment_count=len(context.version.segments),
            verified_citations=verified_citations,
        ):
            invalid_citation_count += max(1, len(output_gap.source_citations))
            continue

        key = gap_dedupe_key(verified_gap)
        candidate = VerifiedGap(output=verified_gap, citations=verified_citations)
        if key not in deduped or verified_gap.confidence > deduped[key].output.confidence:
            deduped[key] = candidate

    for verified_gap in deduped.values():
        gap = GapFinding(
            analysis_run_id=context.analysis_run.id,
            category=verified_gap.output.category,
            title=verified_gap.output.title,
            description=verified_gap.output.description,
            severity=verified_gap.output.severity,
            evidence_type=verified_gap.output.evidence_type,
            related_fact_ids=verified_gap.output.related_fact_ids,
            absence_basis=verified_gap.output.absence_basis.model_dump() if verified_gap.output.absence_basis else None,
            confidence=verified_gap.output.confidence,
            status="DRAFT",
        )
        db.add(gap)
        db.flush()
        for citation in verified_gap.citations:
            db.add(
                GapFindingCitation(
                    gap_finding_id=gap.id,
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

    complete_analysis_run(
        db,
        context,
        completed_event_type="gap_analysis_completed",
        result_count_field="gap_count",
        result_count=len(deduped),
        result_message_key="gaps",
        valid_citation_count=sum(len(gap.citations) for gap in deduped.values()),
        invalid_citation_count=invalid_citation_count,
    )

    return get_gap_analysis_run(db, context.analysis_run.id)


def latest_completed_fact_analysis(
    db: Session,
    *,
    document_id: str,
    document_version_id: str,
) -> AnalysisRun | None:
    return latest_usable_fact_analysis(db, document_id=document_id, document_version_id=document_version_id)


def get_gap_analysis_run(db: Session, analysis_id: str) -> AnalysisRun:
    analysis = (
        db.query(AnalysisRun)
        .options(
            selectinload(AnalysisRun.ai_calls),
            selectinload(AnalysisRun.gap_findings).selectinload(GapFinding.citations),
            selectinload(AnalysisRun.human_reviews),
        )
        .filter(AnalysisRun.id == analysis_id)
        .one_or_none()
    )
    if analysis is None:
        raise GapAnalysisError("analysis_not_found", "Az elemzés nem található.", status_code=404)
    return analysis


def get_gaps_for_analysis(db: Session, analysis_id: str) -> list[GapFinding]:
    analysis = get_gap_analysis_run(db, analysis_id)
    return analysis.gap_findings


def render_facts(facts: list[Fact]) -> str:
    rendered: list[str] = []
    warned_runs = set()
    for fact in facts:
        run = getattr(fact, "analysis_run", None)
        if run is not None and run.status == RUN_STATUS_SUCCEEDED_WITH_WARNINGS and run.id not in warned_runs:
            warned_runs.add(run.id)
            evidence = (run.settings_snapshot or {}).get("fact_evidence_validation", {})
            rendered.extend(
                [
                    f"FACT_EXTRACTION_RUN {run.id}",
                    "FACT_EXTRACTION_STATUS SUCCEEDED_WITH_WARNINGS",
                    "FACT_INPUT_PARTIAL true",
                    f"QUARANTINED_CITATIONS {evidence.get('rejected_citation_count', run.invalid_citation_count)}",
                    f"EXCLUDED_FACT_CANDIDATES {evidence.get('rejected_candidate_count', 0)}",
                    "SEMANTIC_SUPPORT_VERIFIED false",
                    "FACT_EXTRACTION_EXHAUSTIVENESS NOT_ESTABLISHED",
                ]
            )
    for fact in facts:
        rendered.append(f"FACT {fact.id}")
        rendered.append(f"FACT_CATEGORY {fact.category}")
        rendered.append(f"STATUS {fact.status}")
        rendered.append(f"STATEMENT {fact.statement}")
        if fact.normalized_value:
            rendered.append(f"NORMALIZED_VALUE {fact.normalized_value}")
    return "\n".join(rendered)


def is_supported_gap(
    gap: StructuredGapOutput,
    *,
    fact_categories: set[str],
    document_text: str,
    segment_count: int,
    verified_citations: list[VerifiedCitation],
) -> bool:
    if gap.evidence_type == "SOURCE_CITED":
        return bool(verified_citations)
    if gap.absence_basis is None:
        return False
    if gap.absence_basis.checked_segments_count > segment_count:
        return False
    return absence_is_not_contradicted(gap.category, fact_categories=fact_categories, document_text=document_text)


def absence_is_not_contradicted(category: str, *, fact_categories: set[str], document_text: str) -> bool:
    text = document_text.casefold()
    if category == "missing_responsibility":
        return "responsibility" not in fact_categories and "felelős szervezeti egység" not in text
    if category == "missing_deadline":
        return "deadline" not in fact_categories and "határidő" not in text
    if category == "missing_amount":
        return "amount" not in fact_categories and "költség" not in text and "ft" not in text
    if category == "missing_funding_source":
        return "finanszíroz" not in text and "fedezet" not in text and "forrás" not in text
    if category == "missing_decision_proposal":
        return (
            "decision" not in fact_categories and "döntési javaslat" not in text and "határozati javaslat" not in text
        )
    if category == "missing_objective":
        return "objective" not in fact_categories and "cél" not in text and "tervezi" not in text
    if category == "missing_legal_reference":
        return "legal_reference" not in fact_categories and "jogszabály" not in text and "rendelet" not in text
    return True


def gap_dedupe_key(gap: StructuredGapOutput) -> tuple[str, str]:
    return (gap.category, " ".join(gap.title.casefold().split()))
