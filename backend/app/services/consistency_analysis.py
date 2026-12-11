from dataclasses import dataclass

from sqlalchemy.orm import Session, selectinload

from app.ai.factory import create_ai_provider
from app.ai.schemas import ConsistencyAnalysisOutput, StructuredConsistencyFindingOutput
from app.models.document import (
    AnalysisRun,
    ConsistencyFinding,
    ConsistencyFindingCitation,
)
from app.prompts.consistency_analysis import PROMPT_VERSION, SYSTEM_INSTRUCTION, WORKFLOW_VERSION, build_user_prompt
from app.services.analysis_pipeline import (
    AnalysisPipelineError,
    VerifiedCitation,
    begin_analysis_run,
    complete_analysis_run,
    fail_schema_mismatch,
    get_ready_document_for_analysis,
    render_segments,
    run_provider_call,
    verify_citation,
)
from app.services.gap_analysis import latest_completed_fact_analysis, render_facts


class ConsistencyAnalysisError(AnalysisPipelineError):
    pass


@dataclass(frozen=True)
class RoleCitation:
    citation_role: str
    citation: VerifiedCitation

    @property
    def identity(self) -> tuple[str, str, int, int]:
        return (
            self.citation_role,
            self.citation.segment_id,
            self.citation.source_start,
            self.citation.source_end,
        )


@dataclass(frozen=True)
class VerifiedConsistencyFinding:
    output: StructuredConsistencyFindingOutput
    citations: list[RoleCitation]


def start_consistency_analysis(db: Session, *, document_id: str) -> AnalysisRun:
    ready = get_ready_document_for_analysis(
        db,
        document_id=document_id,
        error_type=ConsistencyAnalysisError,
        needs_ocr_message="A dokumentum OCR-feldolgozást igényel, ezért az ellentmondásvizsgálat nem indítható.",
        not_processed_message="Csak sikeresen feldolgozott dokumentumon indítható ellentmondásvizsgálat.",
        empty_content_message="A dokumentumban nincs kinyert szöveg az ellentmondásvizsgálathoz.",
        require_nonblank_text=True,
    )

    fact_analysis = latest_completed_fact_analysis(
        db, document_id=ready.document.id, document_version_id=ready.version.id
    )
    if fact_analysis is None or not fact_analysis.facts:
        raise ConsistencyAnalysisError(
            "fact_analysis_required",
            "Az ellentmondásvizsgálat előtt futtasd a ténykinyerést.",
        )

    context = begin_analysis_run(
        db,
        ready,
        analysis_type="CONSISTENCY_ANALYSIS",
        workflow_version=WORKFLOW_VERSION,
        prompt_version=PROMPT_VERSION,
        started_event_type="consistency_analysis_started",
        failure_event_type="consistency_analysis_failed",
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
        error_type=ConsistencyAnalysisError,
    )
    if not isinstance(result.output, ConsistencyAnalysisOutput):
        fail_schema_mismatch(
            db,
            context,
            error_type=ConsistencyAnalysisError,
            user_message="Az AI válasza nem ellentmondásvizsgálati sémát adott vissza.",
        )

    segments_by_id = {segment.id: segment for segment in context.version.segments}
    invalid_citation_count = 0
    deduped: dict[tuple[str, str, str], VerifiedConsistencyFinding] = {}

    for output_finding in result.output.findings:
        role_citations: list[RoleCitation] = []
        for citation in output_finding.source_citations:
            verified = verify_citation(
                citation,
                document_version_id=context.version.id,
                segments_by_id=segments_by_id,
            )
            if verified is None:
                invalid_citation_count += 1
            else:
                role_citations.append(RoleCitation(citation_role=citation.citation_role, citation=verified))

        if not has_required_claim_citations(role_citations):
            invalid_citation_count += max(1, len(output_finding.source_citations))
            continue

        key = consistency_dedupe_key(output_finding)
        candidate = VerifiedConsistencyFinding(
            output=output_finding,
            citations=dedupe_role_citations(role_citations),
        )
        if key not in deduped or output_finding.confidence > deduped[key].output.confidence:
            deduped[key] = candidate

    for verified_finding in deduped.values():
        finding = ConsistencyFinding(
            analysis_run_id=context.analysis_run.id,
            category=verified_finding.output.category,
            summary=verified_finding.output.summary,
            claim_a=verified_finding.output.claim_a,
            claim_b=verified_finding.output.claim_b,
            explanation=verified_finding.output.explanation,
            confidence=verified_finding.output.confidence,
            severity=verified_finding.output.severity,
            status="DRAFT",
        )
        db.add(finding)
        db.flush()
        for role_citation in verified_finding.citations:
            citation = role_citation.citation
            db.add(
                ConsistencyFindingCitation(
                    consistency_finding_id=finding.id,
                    citation_role=role_citation.citation_role,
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
        completed_event_type="consistency_analysis_completed",
        result_count_field="consistency_count",
        result_count=len(deduped),
        result_message_key="findings",
        valid_citation_count=sum(len(finding.citations) for finding in deduped.values()),
        invalid_citation_count=invalid_citation_count,
    )

    return get_consistency_analysis_run(db, context.analysis_run.id)


def has_required_claim_citations(citations: list[RoleCitation]) -> bool:
    roles = {citation.citation_role for citation in citations}
    return "claim_a" in roles and "claim_b" in roles


def dedupe_role_citations(citations: list[RoleCitation]) -> list[RoleCitation]:
    seen: set[tuple[str, str, int, int]] = set()
    deduped: list[RoleCitation] = []
    for citation in citations:
        if citation.identity in seen:
            continue
        seen.add(citation.identity)
        deduped.append(citation)
    return deduped


def consistency_dedupe_key(finding: StructuredConsistencyFindingOutput) -> tuple[str, str, str]:
    return (
        finding.category,
        " ".join(finding.claim_a.casefold().split()),
        " ".join(finding.claim_b.casefold().split()),
    )


def get_consistency_analysis_run(db: Session, analysis_id: str) -> AnalysisRun:
    analysis = (
        db.query(AnalysisRun)
        .options(
            selectinload(AnalysisRun.ai_calls),
            selectinload(AnalysisRun.consistency_findings).selectinload(ConsistencyFinding.citations),
            selectinload(AnalysisRun.human_reviews),
        )
        .filter(AnalysisRun.id == analysis_id)
        .one_or_none()
    )
    if analysis is None:
        raise ConsistencyAnalysisError("analysis_not_found", "Az elemzés nem található.", status_code=404)
    return analysis


def get_consistency_findings_for_analysis(db: Session, analysis_id: str) -> list[ConsistencyFinding]:
    analysis = get_consistency_analysis_run(db, analysis_id)
    return analysis.consistency_findings
