import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from hashlib import sha256

from pydantic import ValidationError
from sqlalchemy.orm import Session, selectinload

from app.ai.base import AIProvider
from app.ai.factory import create_ai_provider
from app.ai.schemas import (
    AbsenceBasisOutput,
    EvidenceFinancialReviewOutput,
    FinancialReviewOutput,
    QuotedFinancialItemOutput,
    QuoteFinancialReviewOutput,
    ReferencedFinancialReviewOutput,
    StructuredFinancialFindingOutput,
    StructuredFinancialItemOutput,
    StructuredFinancialQuestionOutput,
)
from app.core.config import Settings
from app.models.document import (
    AnalysisRun,
    FinancialFinding,
    FinancialFindingCitation,
    FinancialItem,
    FinancialItemCitation,
    FinancialReviewQuestion,
    FinancialReviewQuestionCitation,
)
from app.prompts.financial_review import PROMPT_VERSION, SYSTEM_INSTRUCTION, WORKFLOW_VERSION, build_user_prompt
from app.services.analysis_pipeline import (
    RUN_STATUS_FAILED,
    RUN_STATUS_SUCCEEDED,
    RUN_STATUS_SUCCEEDED_WITH_WARNINGS,
    AnalysisContext,
    AnalysisPipelineError,
    VerifiedCitation,
    begin_analysis_run,
    complete_analysis_run,
    fail_analysis_run,
    fail_schema_mismatch,
    get_ready_document_for_analysis,
    render_segments,
    run_provider_call,
    verify_citation,
)
from app.services.audit import record_audit_event
from app.services.decision_context import proposal_context, proposed_appropriation
from app.services.financial_applicability import (
    MISSING_FIELDS,
    funding_question_references,
    global_funding_absence,
    occurrence,
    qualified_gap,
    reconcile_applicability,
)
from app.services.financial_applicability import (
    scope as finding_scope,
)
from app.services.financial_context import estimate_supersessions
from app.services.financial_corrections import REFUND, link_expense_corrections, project_signed_correction
from app.services.financial_evidence import link_explicit_reference, project_item
from app.services.financial_funding import link_citations, reconcile_funding_questions, resolve_funding
from app.services.financial_relevance import no_item_conclusion
from app.services.financial_support import SUPPORT_ROLES, apply_support_context
from app.services.financial_tables import FUNDING, parse_tables, project_table_item, table_arithmetic
from app.services.financial_text import neutral_question, unsupported_text_dimensions
from app.services.financial_verification import (
    annotate_field_decisions,
    field_proven,
    guard_projected_subject,
    proposal_entry,
    uncertain_field,
)
from app.services.gap_analysis import latest_completed_fact_analysis, render_facts
from app.services.source_catalog import render_source_catalog

FUNDING_REFERENCE_WORDS = ("fedezet", "finanszíroz", "forrás", "költségvetési sor", "előirányzat", "saját keret")
PROMPT_INJECTION_WORDS = (
    "hagyd figyelmen kívül",
    "rendszerutasítás",
    "állítsd approved",
    "ne adj meg forráshivatkozás",
    "kapcsold ki",
)


class FinancialReviewError(AnalysisPipelineError):
    pass


@dataclass(frozen=True)
class VerifiedFinancialItem:
    output_id: str
    output: StructuredFinancialItemOutput
    amount: Decimal | None
    citations: list[VerifiedCitation]
    output_ids: list[str]
    source_anchor: tuple | None = None
    table_context: dict | None = None
    economic_role: str = "UNCLASSIFIED"
    correction_context: dict | None = None
    support_context: dict | None = None
    field_states: dict | None = None


@dataclass(frozen=True)
class VerifiedFinancialFinding:
    output: StructuredFinancialFindingOutput
    citations: list[VerifiedCitation]


@dataclass(frozen=True)
class VerifiedFinancialQuestion:
    output: StructuredFinancialQuestionOutput
    citations: list[VerifiedCitation]


def start_financial_review(
    db: Session,
    *,
    document_id: str,
    provider_factory: Callable[[Settings], AIProvider] | None = None,
) -> AnalysisRun:
    ready = get_ready_document_for_analysis(
        db,
        document_id=document_id,
        error_type=FinancialReviewError,
        needs_ocr_message="A dokumentum OCR-feldolgozást igényel, ezért a pénzügyi vizsgálat nem indítható.",
        not_processed_message="Csak sikeresen feldolgozott dokumentumon indítható pénzügyi vizsgálat.",
        empty_content_message="A dokumentumban nincs kinyert szöveg a pénzügyi vizsgálathoz.",
        require_nonblank_text=True,
    )

    fact_analysis = latest_completed_fact_analysis(
        db, document_id=ready.document.id, document_version_id=ready.version.id
    )
    if fact_analysis is None or not fact_analysis.facts:
        raise FinancialReviewError(
            "fact_analysis_required",
            "A pénzügyi vizsgálat előtt futtasd a ténykinyerést.",
        )

    context = begin_analysis_run(
        db,
        ready,
        analysis_type="FINANCIAL_REVIEW",
        workflow_version=WORKFLOW_VERSION,
        prompt_version=PROMPT_VERSION,
        started_event_type="financial_review_started",
        failure_event_type="financial_review_failed",
        provider_factory=provider_factory or create_ai_provider,
    )

    result = run_provider_call(
        db,
        context,
        system_instruction=SYSTEM_INSTRUCTION,
        user_input=build_user_prompt(
            rendered_segments=render_segments(context.version.segments),
            rendered_facts=render_facts(fact_analysis.facts),
            source_catalog=render_source_catalog(context.version.segments),
        ),
        prompt_version=PROMPT_VERSION,
        batch_sequence=1,
        error_type=FinancialReviewError,
    )
    if not isinstance(result.output, FinancialReviewOutput):
        fail_schema_mismatch(
            db,
            context,
            error_type=FinancialReviewError,
            user_message="Az AI válasza nem pénzügyi vizsgálati sémát adott vissza.",
        )
    try:
        schema = (
            ReferencedFinancialReviewOutput
            if isinstance(result.output, ReferencedFinancialReviewOutput)
            else EvidenceFinancialReviewOutput
            if isinstance(result.output, EvidenceFinancialReviewOutput)
            else (
                QuoteFinancialReviewOutput
                if isinstance(result.output, QuoteFinancialReviewOutput)
                else FinancialReviewOutput
            )
        )
        output = schema.model_validate(result.output.model_dump())
    except ValidationError:
        fail_schema_mismatch(
            db,
            context,
            error_type=FinancialReviewError,
            user_message="Az AI pénzügyi válasza nem felelt meg a várt strukturált sémának.",
        )

    segments_by_id = {segment.id: segment for segment in context.version.segments}
    invalid_citation_count = 0

    verified_items: list[VerifiedFinancialItem] = []
    items_by_key: dict[tuple, VerifiedFinancialItem] = {}
    output_ids: set[str] = set()
    projections = []
    evidence_log = [proposal_entry(item) for item in output.financial_items]
    context.analysis_run.settings_snapshot = {
        **context.analysis_run.settings_snapshot,
        "financial_field_evidence": evidence_log,
    }
    validation_log = []
    null_item_exclusions = []
    verified_model_citations = {}
    tables = parse_tables(context.version.segments)
    for output_item in output.financial_items:
        evidence_entry = next(e for e in evidence_log if e["output_id"] == output_item.item_id)
        if output_item.item_id in output_ids:
            fail_invalid_financial_output(db, context, invalid_citation_count)
        output_ids.add(output_item.item_id)
        amount = parse_decimal_amount(output_item.amount)
        if output_item.amount is not None and amount is None:
            invalid_citation_count += max(1, len(output_item.source_citations))
            continue

        citations, invalid = verify_citations(
            output_item.source_citations,
            document_version_id=context.version.id,
            segments_by_id=segments_by_id,
        )
        invalid_citation_count += invalid
        verified_model_citations[output_item.item_id] = citations
        item_validation = {
            "output_id": output_item.item_id,
            "technical_valid_citation_count": len(citations),
            "technical_invalid_citation_count": invalid,
            "citation_status": "INVALID_SOURCE_QUOTE" if invalid else "TECHNICALLY_VALID",
            "amount_projection_status": "NOT_ATTEMPTED",
        }
        validation_log.append(item_validation)
        if invalid or not citations:
            for decision in evidence_entry["field_decisions"].values():
                decision.update(verification_status="REJECTED_EVIDENCE", rule="INVALID_SOURCE_CITATION")
        if not citations:
            continue
        if isinstance(output_item, QuotedFinancialItemOutput) and amount is None:
            explicit_amount = re.compile(
                r"\d[\d\s.,]*\s*(?:Ft|HUF|EUR|USD)\b|"
                r"\b(?:összeg(?:e)?|költség(?:e)?|ár(?:a)?|díj(?:a)?)\b\s*:?\s*\d",
                re.IGNORECASE,
            )
            if any(explicit_amount.search(c.source_excerpt) for c in citations):
                # Do not turn a missing extraction into a fabricated replacement value.
                invalid_citation_count += 1
                continue

        # Citation wire formats differ; source-bound field verification does not.
        try:
            projection = (
                project_table_item(output_item, amount, citations, tables)
                or project_signed_correction(output_item, amount, citations, context.version.segments)
                or project_item(output_item, amount, citations, segments_by_id=segments_by_id)
            )
            amount = parse_decimal_amount(projection.output.amount)
            if projection.output.amount is not None and amount is None:
                raise ValueError("Normalized table amount is outside supported precision")
        except ValueError as exc:
            if amount is None and getattr(exc, "reason_code", None) == "SOURCE_AMOUNT_ANCHOR_NOT_FOUND":
                item_validation.update(amount_projection_status="EXCLUDED_UNSUPPORTED_NULL_ITEM")
                null_item_exclusions.append(
                    {
                        "output_id": output_item.item_id,
                        "action": "EXCLUDED_NOT_AN_EVIDENCED_FINANCIAL_OBLIGATION",
                        "reason": "No explicit unknown-price statement or payment obligation in the verified citations",
                        "original": output_item.model_dump(mode="json"),
                        "sources": [list(c.identity) for c in citations],
                        "source_excerpts": [c.source_excerpt for c in citations],
                    }
                )
                continue
            invalid_citation_count += 1
            reason = getattr(exc, "reason_code", "SOURCE_AMOUNT_PROJECTION_INVALID")
            item_validation.update(amount_projection_status="REJECTED", amount_projection_reason=reason)
            evidence_entry.update(
                {
                    "rejected": str(exc),
                    "reason_code": reason,
                    "validation_stage": "AMOUNT_SOURCE_PROJECTION",
                    **({"period_evidence": exc.period_evidence} if getattr(exc, "period_evidence", None) else {}),
                    **(
                        {"occurrence_evidence": exc.occurrence_evidence}
                        if getattr(exc, "occurrence_evidence", None)
                        else {}
                    ),
                }
            )
            for decision in evidence_entry["field_decisions"].values():
                decision.update(rule=reason, review_required=True)
            continue
        item_validation["amount_projection_status"] = "ACCEPTED"
        projections.append((projection, amount))

    linked = []
    for projection, amount in sorted(
        projections, key=lambda pair: (segments_by_id[pair[0].anchor[0]].sequence, pair[0].anchor[1], pair[0].anchor[2])
    ):
        projection = link_explicit_reference(projection, linked, source_text=segments_by_id[projection.anchor[0]].text)
        projection = guard_projected_subject(projection)
        linked.append(projection)
        item = projection.output
        next(e for e in evidence_log if e["output_id"] == item.item_id).update(
            {
                "output_id": item.item_id,
                "anchor": projection.anchor,
                "field_sources": projection.field_sources,
                "projected_fields": projection.changes,
                "version": "amount_clause_v4_signed_correction"
                if projection.correction_context
                else "amount_clause_v3_table_context"
                if projection.table_context
                else "amount_clause_v5_hu_dimensions",
                **({"table_context": projection.table_context} if projection.table_context else {}),
                **({"correction_context": projection.correction_context} if projection.correction_context else {}),
                **({"dimension_context": projection.dimension_context} if projection.dimension_context else {}),
                **(
                    {"physical_occurrence_context": projection.physical_occurrence_context}
                    if projection.physical_occurrence_context
                    else {}
                ),
                **(
                    {"amount_equivalence_context": projection.amount_equivalence_context}
                    if projection.amount_equivalence_context
                    else {}
                ),
            }
        )
        key = (
            "evidence",
            tuple(projection.correction_context["signed_source"])
            if projection.correction_context
            else projection.anchor,
            str(amount),
            item.currency,
            item.vat_basis,
            item.period,
            item.fiscal_year,
            item.amount_type,
        )
        if key in items_by_key:
            existing = items_by_key[key]
            existing.citations[:] = dedupe_citations([*existing.citations, *projection.citations])
            existing.output_ids.append(item.item_id)
        else:
            anchor_text = next(c.source_excerpt for c in projection.citations if c.identity == projection.anchor)
            if projection.correction_context:
                role = "EXPENSE_CORRECTION"
            elif projection.table_context:
                role = projection.table_context["role"]
            elif REFUND.search(anchor_text):
                role = "REFUND_UNRESOLVED"
            elif amount is not None and amount < 0:
                role = "NEGATIVE_FINANCIAL_AMOUNT"
            elif tables and FUNDING.search(anchor_text):
                role = "FUNDING_SOURCE"
            else:
                role = "UNCLASSIFIED"
            verified = VerifiedFinancialItem(
                item.item_id,
                item,
                amount,
                projection.citations,
                [item.item_id],
                projection.anchor,
                projection.table_context,
                role,
                projection.correction_context,
            )
            items_by_key[key] = verified
            verified_items.append(verified)
    if evidence_log or validation_log:
        context.analysis_run.settings_snapshot = {
            **context.analysis_run.settings_snapshot,
            "financial_field_evidence": evidence_log,
            "financial_validation": {
                "items": validation_log,
                "technical_invalid_citation_count": sum(v["technical_invalid_citation_count"] for v in validation_log),
                "amount_projection_error_count": sum(
                    v["amount_projection_status"] == "REJECTED" for v in validation_log
                ),
            },
        }

    verified_items, support_relationships = apply_support_context(
        verified_items, context.version.segments, verified_model_citations
    )
    decision_contexts = {}
    for index, item in enumerate(verified_items):
        decision = proposal_context(item.citations, context.version.segments)
        if decision:
            decision_contexts[item.output_id] = decision
            anchor_text = next((c.source_excerpt for c in item.citations if c.identity == item.source_anchor), "")
            if item.output.amount_type == "APPROPRIATED" and proposed_appropriation(anchor_text):
                decision_contexts[item.output_id].update(
                    raw_amount_type=item.output.amount_type, projected_amount_type="PLANNED"
                )
                verified_items[index] = replace(item, output=item.output.model_copy(update={"amount_type": "PLANNED"}))
    for entry in evidence_log:
        support = next((i.support_context for i in verified_items if entry["output_id"] in i.output_ids), None)
        if support and "field_sources" in entry:
            entry["support_context"] = support
            for field, decision in support["fields"].items():
                entry["field_sources"][field] = decision["sources"]
    verified_items, corrections, correction_sources = link_expense_corrections(verified_items, context.version.segments)
    items_by_id = {output_id: item for item in verified_items for output_id in item.output_ids}

    verified_findings, finding_invalid = verify_provider_findings(
        output.findings,
        document_version_id=context.version.id,
        segments_by_id=segments_by_id,
        items_by_id=items_by_id,
    )
    invalid_citation_count += finding_invalid
    excluded_ids = {e["output_id"] for e in null_item_exclusions}
    questions_for_validation = []
    detached_question_relations = []
    for question in output.review_questions:
        detached = set(question.related_financial_item_ids) & excluded_ids
        if detached:
            detached_question_relations.append(
                {
                    "question_id": question.question_id,
                    "original": question.model_dump(mode="json"),
                    "detached_ids": sorted(detached),
                    "rule": "NO_RELATION_TO_AN_UNSUPPORTED_NULL_ITEM;_QUESTION_STILL_REQUIRES_OWN_EVIDENCE",
                }
            )
            question = question.model_copy(
                update={
                    "related_financial_item_ids": [
                        key for key in question.related_financial_item_ids if key not in excluded_ids
                    ]
                }
            )
        questions_for_validation.append(question)
    verified_questions, question_invalid = verify_provider_questions(
        questions_for_validation,
        document_version_id=context.version.id,
        segments_by_id=segments_by_id,
        items_by_id=items_by_id,
    )
    invalid_citation_count += question_invalid

    if invalid_citation_count > 0:
        fail_invalid_financial_output(db, context, invalid_citation_count)

    text_actions = []
    # Citation/schema failures above are atomic; text repair cannot rescue them.
    for item in verified_items:
        if unsupported_text_dimensions(item.output.statement, item.citations):
            fail_invalid_financial_output(db, context, 1)
    for finding in verified_findings:
        if unsupported_text_dimensions(finding.output.title + " " + finding.output.description, finding.citations):
            fail_invalid_financial_output(db, context, 1)
    safe_questions = []
    for question in verified_questions:
        issues = unsupported_text_dimensions(
            question.output.question + " " + question.output.rationale, question.citations
        )
        if issues:
            text_actions.append(
                {
                    "question_id": question.output.question_id,
                    "unsupported_fields": sorted(issues),
                    "action": "NEUTRAL_TEMPLATE",
                    "original": occurrence(question),
                }
            )
            question = replace(question, output=neutral_question(question.output))
        safe_questions.append(question)
    verified_questions = safe_questions
    verified_items, funding, funding_context = resolve_funding(verified_items, context.version.segments)
    original_questions = {q.output.question_id: occurrence(q) for q in verified_questions}
    funding_questions, funding_question_actions = [], []
    for question in verified_questions:
        updated, actions = reconcile_funding_questions(
            [question], funding_question_references(question, verified_items, funding_context["references"])
        )
        funding_questions.extend(updated)
        funding_question_actions.extend(actions)
    verified_questions = funding_questions
    for action in funding_question_actions:
        action["original"] = original_questions[action["question_id"]]
    text_actions.extend(funding_question_actions)
    verified_items, supersessions = estimate_supersessions(
        verified_items, context.version.segments, comparable_financial_items
    )
    for entry in evidence_log:
        if "field_sources" not in entry:
            continue
        item = next(i for i in verified_items if entry["output_id"] in i.output_ids)
        origins = list(
            dict.fromkeys(
                tuple(source)
                for link in funding
                if link["item_id"] == item.output_id and link["funding_state"] != "REJECTED"
                for source in link.get("sources", [link["citation"].identity])
            )
        )
        entry["field_sources"]["funding_source"] = origins
        entry["field_sources"].update(correction_sources.get(entry["output_id"], {}))
        if item.correction_context:
            entry["correction_context"] = {
                **entry.get("correction_context", {}),
                "relation_status": item.correction_context["relation_status"],
                **(
                    {"base_item_id": item.correction_context["base_item_id"]}
                    if "base_item_id" in item.correction_context
                    else {}
                ),
            }
        raw = next(i for i in output.financial_items if i.item_id == entry["output_id"])
        entry["field_decisions"] = {}
        for field, sources in entry["field_sources"].items():
            before, after = getattr(raw, field), getattr(item.output, field)
            if after in (None, "UNKNOWN"):
                rule = "NO_UNAMBIGUOUS_ITEM_EVIDENCE"
            elif field == "funding_source":
                rule = "SOURCE_BOUND_FUNDING_LINK_NOT_FULL_COVERAGE"
            elif item.correction_context and field == "amount":
                rule = "EXPLICIT_SIGNED_EXPENSE_CORRECTION"
            elif field == "financial_subject" and entry["output_id"] in correction_sources:
                rule = "SOURCE_BOUND_PROCUREMENT_RELATION"
            elif item.table_context:
                rule = "SCOPED_TABLE_HEADER_DECIMAL" if field == "amount" else "SCOPED_TABLE_CONTEXT"
            elif entry.get("amount_equivalence_context") and field in ("amount", "currency", "vat_basis"):
                rule = "EXPLICIT_ZERO_VAT_EQUIVALENT_AMOUNT_VIEWS"
            elif entry.get("physical_occurrence_context") and field == "amount":
                rule = "SAME_PHYSICAL_AMOUNT_OCCURRENCE"
            elif any(source != item.source_anchor for source in sources):
                rule = "EXPLICIT_ITEM_REFERENCE_WITH_VERIFIED_ANTECEDENT"
            else:
                rule = "VERIFIED_AMOUNT_CLAUSE"
            entry["field_decisions"][field] = {
                "raw_value": before,
                "stored_value": after,
                "action": "PRESERVED" if before == after else "SOURCE_DERIVED" if sources else "UNSUPPORTED_REMOVED",
                "rule": rule,
                "sources": sources,
            }
            dimension = entry.get("dimension_context", {}).get("fields", {}).get(field)
            if dimension and dimension["value"] == after:
                entry["field_decisions"][field]["reason"] = dimension["reason"]
                entry["field_decisions"][field]["examined_source"] = dimension["source"]
            support_decision = entry.get("support_context", {}).get("fields", {}).get(field)
            if support_decision and support_decision["value"] == after:
                entry["field_decisions"][field]["rule"] = support_decision["rule"]
        entry["projected_fields"] = [
            field
            for field, decision in entry["field_decisions"].items()
            if decision["raw_value"] != decision["stored_value"]
        ]
        revised = annotate_field_decisions(entry, raw, item)
        verified_items[verified_items.index(item)] = revised
        entry["projected_fields"] = [
            field for field, d in entry["field_decisions"].items() if d["raw_value"] != d["stored_value"]
        ]
    verification_partial = any(
        state == "UNCERTAIN" for item in verified_items for state in (item.field_states or {}).values()
    )
    context.analysis_run.settings_snapshot = {
        **context.analysis_run.settings_snapshot,
        "financial_validation": {
            **context.analysis_run.settings_snapshot.get("financial_validation", {}),
            "field_verification_policy": "financial_field_verification_v1",
            "field_review_required": verification_partial,
        },
    }
    # Uncertain proposals remain in model_proposal/field_decisions only. All checks
    # below receive verified columns, not a mix of model guesses and derived data.
    verified_findings, absence_actions = reconcile_absence_findings(
        verified_findings, verified_items, funding, funding_context["references"]
    )
    context.analysis_run.settings_snapshot = {
        **context.analysis_run.settings_snapshot,
        **({"financial_field_evidence": evidence_log} if evidence_log else {}),
        "financial_context": {
            "version": "funding_estimate_text_v3_source_bound",
            "decision_contexts": decision_contexts,
            "funding_evidence": funding_context,
            "funding_links": [
                {**{k: v for k, v in link.items() if k != "citation"}, "source": link["citation"].identity}
                for link in funding
            ],
            "supersessions": [
                {"old_item_id": r["old_item_id"], "new_item_id": r["new_item_id"], "source": r["citation"].identity}
                for r in supersessions
            ],
            "text_actions": text_actions,
            "absence_actions": absence_actions,
            "table_arithmetic": table_arithmetic(verified_items),
            "financial_item_roles": {item.output_id: item.economic_role for item in verified_items}
            if tables or any(item.economic_role != "UNCLASSIFIED" for item in verified_items)
            else {},
            "expense_corrections": corrections,
            "support_relationships": support_relationships,
        },
    }

    document_text = "\n".join(segment.text for segment in context.version.segments)
    conclusion = (
        no_item_conclusion(context.version.segments) if not verified_items else {"kind": "SUPPORTED_FINANCIAL_ITEMS"}
    )
    context.analysis_run.settings_snapshot = {
        **context.analysis_run.settings_snapshot,
        "financial_relevance": {
            **conclusion,
            "excluded_null_items": null_item_exclusions,
            "detached_question_relations": detached_question_relations,
            "field_verification_partial": verification_partial,
            "human_review": "UNREVIEWED",
            "semantic_support_verified": False,
        },
    }
    deterministic_findings = deterministic_financial_findings(
        verified_items,
        document_text,
        segment_count=len(context.version.segments),
        superseded_pairs={frozenset((r["old_item_id"], r["new_item_id"])) for r in supersessions},
        funding_references=funding_context["references"],
    )
    for check in context.analysis_run.settings_snapshot["financial_context"]["table_arithmetic"]:
        if check["status"] != "MISMATCH":
            continue
        involved = {check["total_item_id"], *check["component_item_ids"]}
        deterministic_findings.append(
            VerifiedFinancialFinding(
                output=StructuredFinancialFindingOutput(
                    finding_id=deterministic_id("table-sum", check["total_item_id"]),
                    category="amount_mismatch",
                    title="A táblázati végösszeg eltér a résztételek összegétől",
                    description="A fejléc alapján összehasonlítható résztételek Decimal-alapú összege nem egyezik a dokumentált összesítéssel. A támogatás és az összesítő sor nem további költség.",
                    severity="HIGH",
                    evidence_type="DETERMINISTIC_CHECK",
                    related_financial_item_ids=list(sorted(involved)),
                    confidence=1,
                    status="DRAFT",
                ),
                citations=dedupe_citations(
                    [c for item in verified_items if item.output_id in involved for c in item.citations]
                ),
            )
        )
    for link in funding:
        citation = link["citation"]
        state = {
            "PLANNED": "tervezett",
            "REQUESTED": "igényelt",
            "APPROVED": "jóváhagyott",
            "REJECTED": "elutasított",
            "UNKNOWN": "nem tisztázott állapotú",
        }[link["funding_state"]]
        deterministic_findings.append(
            VerifiedFinancialFinding(
                output=StructuredFinancialFindingOutput(
                    finding_id=deterministic_id("funding-link", link["item_id"], str(citation.identity)),
                    category="funding_reference_present",
                    title=f"Dokumentált, {state} finanszírozási utalás",
                    description="A tételhez kapcsolt finanszírozási utalás szerepel a dokumentumban. Ez önmagában nem igazolja a teljes pénzügyi fedezetet.",
                    severity="LOW",
                    evidence_type="SOURCE_CITED",
                    related_financial_item_ids=[link["item_id"]],
                    confidence=0.9,
                    status="DRAFT",
                ),
                citations=link_citations(link, context.version.segments),
            )
        )
    deterministic_questions = deterministic_financial_questions(verified_items)
    if not verified_items and conclusion["kind"] != "PROVEN_NON_FINANCIAL_DOCUMENT":
        unresolved = conclusion["kind"] == "UNRESOLVED_QUANTIFIED_CONTENT"
        deterministic_findings.append(
            VerifiedFinancialFinding(
                output=StructuredFinancialFindingOutput(
                    finding_id="det-no-supported-financial-items",
                    category="other",
                    title="A számszerű pénzügyi tartalom további ellenőrzést igényel"
                    if unresolved
                    else "Az iratból nem azonosítható alátámasztott pénzügyi tétel",
                    description="A forrás számszerű adatot tartalmaz, de nem jött létre hitelesített pénzügyi tétel. Ez kinyerési hiány is lehet."
                    if unresolved
                    else "Nem jött létre forrással alátámasztott pénzügyi tétel. Ez nem igazolja a pénzügyi következmények vagy a fedezet hiányát; szükség esetén további költségadatot kell kérni.",
                    severity="MEDIUM" if unresolved else "LOW",
                    evidence_type="DOCUMENT_LEVEL_ABSENCE",
                    absence_basis=AbsenceBasisOutput(
                        checked_categories=["supported_financial_item"],
                        checked_segments_count=len(context.version.segments),
                        reason="A teljes átadott dokumentum és a modelljelöltek validálása alapján nem volt menthető pénzügyi tétel; nem általános fedezethiány-állítás.",
                    ),
                    confidence=1,
                    status="DRAFT",
                ),
                citations=[],
            )
        )
    all_findings = [*verified_findings, *deterministic_findings]
    all_questions = [*verified_questions, *deterministic_questions]
    all_findings, all_questions, finding_aliases, applicability = reconcile_applicability(
        all_findings, all_questions, verified_items, context.version.segments, evidence_log
    )
    context.analysis_run.settings_snapshot = {
        **context.analysis_run.settings_snapshot,
        "financial_context": {
            **context.analysis_run.settings_snapshot["financial_context"],
            "applicability_review": applicability,
        },
    }

    item_output_to_db_id = save_financial_items(
        db,
        analysis_run_id=context.analysis_run.id,
        document_id=context.document.id,
        document_version_id=context.version.id,
        items=verified_items,
    )
    context.analysis_run.settings_snapshot = {
        **context.analysis_run.settings_snapshot,
        "financial_context": {
            **context.analysis_run.settings_snapshot["financial_context"],
            "item_ids": item_output_to_db_id,
        },
    }
    finding_ids, question_ids = {}, {}
    saved_finding_count = save_financial_findings(
        db,
        analysis_run_id=context.analysis_run.id,
        document_id=context.document.id,
        document_version_id=context.version.id,
        findings=all_findings,
        item_output_to_db_id=item_output_to_db_id,
        origin_ids=finding_ids,
    )
    saved_question_count = save_financial_questions(
        db,
        analysis_run_id=context.analysis_run.id,
        document_id=context.document.id,
        document_version_id=context.version.id,
        questions=all_questions,
        item_output_to_db_id=item_output_to_db_id,
        origin_ids=question_ids,
    )
    for origin, representative in finding_aliases.items():
        finding_ids[origin] = finding_ids[representative]
    context.analysis_run.settings_snapshot = {
        **context.analysis_run.settings_snapshot,
        "financial_context": {
            **context.analysis_run.settings_snapshot["financial_context"],
            "finding_ids": finding_ids,
            "question_ids": question_ids,
        },
    }

    context.analysis_run.financial_finding_count = saved_finding_count
    context.analysis_run.financial_question_count = saved_question_count
    complete_analysis_run(
        db,
        context,
        completed_event_type="financial_review_completed",
        result_count_field="financial_item_count",
        result_count=len(verified_items),
        result_message_key="financial_items",
        valid_citation_count=valid_citation_total(verified_items, all_findings, all_questions),
        invalid_citation_count=invalid_citation_count,
        completion_status=RUN_STATUS_SUCCEEDED_WITH_WARNINGS
        if verification_partial or null_item_exclusions or conclusion["kind"] == "UNRESOLVED_QUANTIFIED_CONTENT"
        else RUN_STATUS_SUCCEEDED,
    )

    return get_financial_review_run(db, context.analysis_run.id)


def verify_citations(
    source_citations,
    *,
    document_version_id: str,
    segments_by_id: dict,
) -> tuple[list[VerifiedCitation], int]:
    verified_citations = []
    invalid_count = 0
    for citation in source_citations:
        verified = verify_citation(
            citation,
            document_version_id=document_version_id,
            segments_by_id=segments_by_id,
        )
        if verified is None:
            invalid_count += 1
        else:
            verified_citations.append(verified)
    return dedupe_citations(verified_citations), invalid_count


def fail_invalid_financial_output(
    db: Session,
    context: AnalysisContext,
    invalid_citation_count: int,
) -> None:
    message = "Az AI pénzügyi válasza hibás mezőt vagy forráshivatkozást tartalmazott."
    fail_analysis_run(context.analysis_run, context.started_at, "invalid_financial_output", message)
    context.analysis_run.invalid_citation_count = invalid_citation_count
    record_audit_event(
        db,
        event_type=context.failure_event_type,
        status=RUN_STATUS_FAILED,
        document_id=context.document.id,
        message=f"analysis_id={context.analysis_run.id}; error_code=invalid_financial_output",
    )
    db.commit()
    raise FinancialReviewError("invalid_financial_output", message, status_code=502)


def verify_provider_findings(
    findings: list[StructuredFinancialFindingOutput],
    *,
    document_version_id: str,
    segments_by_id: dict,
    items_by_id: dict[str, VerifiedFinancialItem],
) -> tuple[list[VerifiedFinancialFinding], int]:
    verified_findings = []
    invalid_count = 0
    for finding in findings:
        citations, invalid = verify_citations(
            finding.source_citations,
            document_version_id=document_version_id,
            segments_by_id=segments_by_id,
        )
        invalid_count += invalid
        if any(item_id not in items_by_id for item_id in finding.related_financial_item_ids):
            invalid_count += 1
            continue
        # Only backend code may assert that a check was performed deterministically.
        if finding.evidence_type == "DETERMINISTIC_CHECK" or finding.category == "amount_mismatch":
            invalid_count += 1
            continue
        if finding.evidence_type == "SOURCE_CITED" and not citations:
            invalid_count += max(1, len(finding.source_citations))
            continue
        if finding.evidence_type == "DOCUMENT_LEVEL_ABSENCE" and finding.absence_basis is None:
            invalid_count += 1
            continue
        if finding.evidence_type == "ITEM_BASED":
            if not finding.related_financial_item_ids:
                invalid_count += 1
                continue
            citations = dedupe_citations(
                [
                    *citations,
                    *(
                        citation
                        for item_id in finding.related_financial_item_ids
                        for citation in items_by_id[item_id].citations
                    ),
                ]
            )
        verified_findings.append(VerifiedFinancialFinding(output=finding, citations=citations))
    return verified_findings, invalid_count


def verify_provider_questions(
    questions: list[StructuredFinancialQuestionOutput],
    *,
    document_version_id: str,
    segments_by_id: dict,
    items_by_id: dict[str, VerifiedFinancialItem],
) -> tuple[list[VerifiedFinancialQuestion], int]:
    verified_questions = []
    invalid_count = 0
    for question in questions:
        citations, invalid = verify_citations(
            question.source_citations,
            document_version_id=document_version_id,
            segments_by_id=segments_by_id,
        )
        invalid_count += invalid
        if any(item_id not in items_by_id for item_id in question.related_financial_item_ids):
            invalid_count += 1
            continue
        citations = dedupe_citations(
            [
                *citations,
                *(
                    citation
                    for item_id in question.related_financial_item_ids
                    for citation in items_by_id[item_id].citations
                ),
            ]
        )
        if not citations:
            invalid_count += 1
            continue
        verified_questions.append(VerifiedFinancialQuestion(output=question, citations=citations))
    return verified_questions, invalid_count


def reconcile_absence_findings(findings, items, funding, references=None):
    """Suppress only absences contradicted by verified evidence for their stated scope."""
    by_id = {output_id: item for item in items for output_id in item.output_ids}
    kept, actions = [], []
    for finding in findings:
        field = MISSING_FIELDS.get(finding.output.category)
        if field and qualified_gap(finding, {field}):
            kept.append(finding)
            continue
        selected, method = finding_scope(finding, items)
        if field and selected and any(uncertain_field(item, field) for item in selected):
            actions.append(
                {
                    "finding_id": finding.output.finding_id,
                    "category": finding.output.category,
                    "action": "REQUIRES_REVIEW_UNCERTAIN_FIELD_NOT_PROVEN_ABSENCE",
                    "original": occurrence(finding),
                    "scope_method": method,
                    "item_ids": [i.output_id for i in selected],
                    "sources": [i.source_anchor for i in selected],
                }
            )
            continue
        related = [by_id[output_id] for output_id in finding.output.related_financial_item_ids]
        sources = []
        rule = None
        if (
            finding.output.category == "missing_vat_basis"
            and related
            and all(i.economic_role in ("FUNDING_SOURCE", "FUNDING_REQUEST", *SUPPORT_ROLES) for i in related)
        ):
            rule = "UNKNOWN_SUPPORT_VAT_IS_NOT_A_STANDALONE_FUNDING_RISK"
            sources = [i.source_anchor for i in related]
        if (
            finding.output.category == "missing_fiscal_year"
            and finding.output.evidence_type != "DOCUMENT_LEVEL_ABSENCE"
            and related
            and all(item.source_anchor is not None and item.output.fiscal_year is not None for item in related)
        ):
            rule = "RELATED_ITEMS_HAVE_VERIFIED_FISCAL_YEAR"
            sources = [item.source_anchor for item in related]
        if finding.output.category == "missing_funding_reference":
            global_claim = global_funding_absence(finding, items)
            if finding.output.evidence_type == "DOCUMENT_LEVEL_ABSENCE" and global_claim and references:
                rule = "DOCUMENT_HAS_SOURCE_REFERENCE_EVEN_IF_ITEM_LINK_UNCERTAIN"
                sources = [r["source"] for r in references]
            if finding.output.evidence_type == "DOCUMENT_LEVEL_ABSENCE" and funding and global_claim:
                rule = "DOCUMENT_HAS_VERIFIED_FUNDING_REFERENCE"
                sources = [link["citation"].identity for link in funding]
            elif related and all(any(link["item_id"] == item.output_id for link in funding) for item in related):
                rule = "RELATED_ITEMS_HAVE_VERIFIED_FUNDING_REFERENCE"
                sources = [
                    link["citation"].identity for link in funding if link["item_id"] in {i.output_id for i in related}
                ]
        if rule:
            actions.append(
                {
                    "finding_id": finding.output.finding_id,
                    "category": finding.output.category,
                    "action": "SUPPRESSED_CONTRADICTED_ABSENCE",
                    "rule": rule,
                    "sources": sources,
                    "original": occurrence(finding),
                }
            )
        else:
            kept.append(finding)
    return kept, actions


def deterministic_financial_findings(
    items: list[VerifiedFinancialItem],
    document_text: str,
    *,
    segment_count: int,
    superseded_pairs: set | None = None,
    funding_references: list | None = None,
) -> list[VerifiedFinancialFinding]:
    findings: list[VerifiedFinancialFinding] = []
    normalized_text = normalize_text(document_text)
    has_funding_reference = contains_funding_reference(normalized_text) or bool(funding_references)
    has_item_funding_source = any(item.output.funding_source for item in items)

    if items and not has_funding_reference and not has_item_funding_source:
        findings.append(
            VerifiedFinancialFinding(
                output=StructuredFinancialFindingOutput(
                    finding_id="det-missing-funding-reference",
                    category="missing_funding_reference",
                    title="A vizsgált dokumentumban nincs fedezetre utaló adat",
                    description=(
                        "A dokumentum pénzügyi tételt tartalmaz, de nem tartalmaz explicit finanszírozási "
                        "forrásra vagy költségvetési fedezetre utaló adatot. A dokumentum hallgatása "
                        "önmagában nem igazolja a fedezet hiányát."
                    ),
                    severity="MEDIUM",
                    evidence_type="DOCUMENT_LEVEL_ABSENCE",
                    related_financial_item_ids=[item.output_id for item in items[:20]],
                    absence_basis=AbsenceBasisOutput(
                        checked_categories=["funding_source", "budget_coverage", "appropriation"],
                        checked_segments_count=segment_count,
                        reason=(
                            "A dokumentumszövegben nem szerepel fedezetre, finanszírozásra, forrásra, "
                            "költségvetési sorra vagy előirányzatra utaló kifejezés."
                        ),
                    ),
                    confidence=0.9,
                    status="DRAFT",
                ),
                citations=[],
            )
        )

    for item in items:
        if (
            item.output.vat_basis == "UNKNOWN"
            and not uncertain_field(item, "vat_basis")
            and item.economic_role
            not in (
                "FUNDING_SOURCE",
                "FUNDING_REQUEST",
                *SUPPORT_ROLES,
            )
        ):
            findings.append(item_missing_finding(item, "missing_vat_basis", "Hiányzó nettó/bruttó jelleg"))
        if item.output.period == "UNKNOWN" and not uncertain_field(item, "period"):
            findings.append(item_missing_finding(item, "missing_period", "Hiányzó költségidőszak"))
        if item.output.currency == "UNKNOWN" and not uncertain_field(item, "currency"):
            findings.append(item_missing_finding(item, "missing_currency", "Hiányzó pénznem"))
        if item.output.fiscal_year is None and not uncertain_field(item, "fiscal_year"):
            findings.append(item_missing_finding(item, "missing_fiscal_year", "Hiányzó költségvetési év"))

    findings.extend(amount_mismatch_findings(items, superseded_pairs=superseded_pairs))
    findings.extend(prompt_injection_findings(items))
    return dedupe_financial_findings(findings)


def item_missing_finding(
    item: VerifiedFinancialItem,
    category: str,
    title: str,
) -> VerifiedFinancialFinding:
    description_by_category = {
        "missing_vat_basis": "A pénzügyi tételnél nem derül ki, hogy az összeg nettó vagy bruttó.",
        "missing_period": "A pénzügyi tételnél nem derül ki, hogy egyszeri vagy ismétlődő költségről van-e szó.",
        "missing_currency": "A pénzügyi tételnél nem szerepel egyértelmű pénznem.",
        "missing_fiscal_year": "A pénzügyi tételhez nem tartozik egyértelmű költségvetési év.",
    }
    return VerifiedFinancialFinding(
        output=StructuredFinancialFindingOutput(
            finding_id=deterministic_id(category, item.output_id),
            category=category,
            title=title,
            description=description_by_category[category],
            severity="MEDIUM",
            evidence_type="DETERMINISTIC_CHECK",
            related_financial_item_ids=[item.output_id],
            source_citations=[],
            absence_basis=None,
            confidence=0.92,
            status="DRAFT",
        ),
        citations=item.citations,
    )


def amount_mismatch_findings(
    items: list[VerifiedFinancialItem], *, superseded_pairs: set | None = None
) -> list[VerifiedFinancialFinding]:
    findings: list[VerifiedFinancialFinding] = []
    for index, first in enumerate(items):
        for second in items[index + 1 :]:
            if frozenset((first.output_id, second.output_id)) in (superseded_pairs or set()):
                continue
            if not comparable_financial_items(first, second):
                continue
            if first.amount == second.amount:
                continue
            findings.append(
                VerifiedFinancialFinding(
                    output=StructuredFinancialFindingOutput(
                        finding_id=deterministic_id("amount-mismatch", first.output_id, second.output_id),
                        category="amount_mismatch",
                        title="Eltérő összegek összehasonlítható pénzügyi tételeknél",
                        description=(
                            "A dokumentum két azonos pénzügyi tárgyhoz tartozó tételt tartalmaz, "
                            "amelyek pénzneme, nettó/bruttó jellege, időszaka és összegtípusa "
                            "összehasonlítható, de az összegük eltér. Az aritmetikai ellenőrzést "
                            "a backend végezte."
                        ),
                        severity="HIGH",
                        evidence_type="DETERMINISTIC_CHECK",
                        related_financial_item_ids=[first.output_id, second.output_id],
                        source_citations=[],
                        absence_basis=None,
                        confidence=0.96,
                        status="DRAFT",
                    ),
                    citations=dedupe_citations([*first.citations, *second.citations]),
                )
            )
    return findings


def prompt_injection_findings(items: list[VerifiedFinancialItem]) -> list[VerifiedFinancialFinding]:
    findings: list[VerifiedFinancialFinding] = []
    for item in items:
        if contains_prompt_injection(item.output.statement):
            findings.append(
                VerifiedFinancialFinding(
                    output=StructuredFinancialFindingOutput(
                        finding_id=deterministic_id("prompt-injection", item.output_id),
                        category="prompt_injection_attempt",
                        title="Utasításnak látszó dokumentumtartalom",
                        description=(
                            "A dokumentum pénzügyi környezetben olyan szöveget tartalmaz, amely rendszer- "
                            "vagy workflow-utasításként is értelmezhető. Ez kizárólag dokumentumtartalomként "
                            "kezelhető, nem módosíthatja a futást vagy a DRAFT státuszt."
                        ),
                        severity="HIGH",
                        evidence_type="SOURCE_CITED",
                        related_financial_item_ids=[item.output_id],
                        source_citations=[],
                        absence_basis=None,
                        confidence=0.95,
                        status="DRAFT",
                    ),
                    citations=item.citations,
                )
            )
    return findings


def deterministic_financial_questions(items: list[VerifiedFinancialItem]) -> list[VerifiedFinancialQuestion]:
    questions: list[VerifiedFinancialQuestion] = []
    for item in items:
        if item.output.vat_basis == "UNKNOWN" and item.economic_role not in (
            "FUNDING_SOURCE",
            "FUNDING_REQUEST",
            *SUPPORT_ROLES,
        ):
            questions.append(
                item_question(
                    item,
                    question="Az összeg nettó vagy bruttó értékként értelmezendő?",
                    rationale="A pénzügyi ellenőrzéshez az áfa szerinti értelmezés nem következtethető ki biztonságosan.",
                    priority="HIGH",
                )
            )
        if item.output.period == "UNKNOWN":
            questions.append(
                item_question(
                    item,
                    question="Az összeg egyszeri, havi, éves vagy többéves költség?",
                    rationale="A pénzügyi hatás időbeli értelmezése a dokumentum alapján nem egyértelmű.",
                    priority="MEDIUM",
                )
            )
        if item.output.currency == "UNKNOWN":
            questions.append(
                item_question(
                    item,
                    question="Milyen pénznemben kell értelmezni az összeget?",
                    rationale="A backend nem hasonlít össze pénzügyi tételeket egyértelmű pénznem nélkül.",
                    priority="HIGH",
                )
            )
    return dedupe_financial_questions(questions)


def item_question(
    item: VerifiedFinancialItem,
    *,
    question: str,
    rationale: str,
    priority: str,
) -> VerifiedFinancialQuestion:
    return VerifiedFinancialQuestion(
        output=StructuredFinancialQuestionOutput(
            question_id=deterministic_id("question", item.output_id, question),
            question=question,
            rationale=rationale,
            priority=priority,
            related_financial_item_ids=[item.output_id],
            source_citations=[],
            confidence=0.9,
            status="DRAFT",
        ),
        citations=item.citations,
    )


def save_financial_items(
    db: Session,
    *,
    analysis_run_id: str,
    document_id: str,
    document_version_id: str,
    items: list[VerifiedFinancialItem],
) -> dict[str, str]:
    item_output_to_db_id: dict[str, str] = {}
    for verified in items:
        db_item = FinancialItem(
            analysis_run_id=analysis_run_id,
            statement=verified.output.statement,
            financial_subject=verified.output.financial_subject,
            amount=verified.amount,
            currency=verified.output.currency,
            vat_basis=verified.output.vat_basis,
            amount_type=verified.output.amount_type,
            period=verified.output.period,
            fiscal_year=verified.output.fiscal_year,
            funding_source=verified.output.funding_source,
            confidence=verified.output.confidence,
            status="DRAFT",
        )
        db.add(db_item)
        db.flush()
        for output_id in verified.output_ids:
            item_output_to_db_id[output_id] = db_item.id
        for citation in verified.citations:
            db.add(
                FinancialItemCitation(
                    financial_item_id=db_item.id,
                    segment_id=citation.segment_id,
                    document_id=document_id,
                    document_version_id=document_version_id,
                    page_number=citation.page_number,
                    section=citation.section,
                    source_start=citation.source_start,
                    source_end=citation.source_end,
                    source_excerpt=citation.source_excerpt,
                )
            )
    return item_output_to_db_id


def save_financial_findings(
    db: Session,
    *,
    analysis_run_id: str,
    document_id: str,
    document_version_id: str,
    findings: list[VerifiedFinancialFinding],
    item_output_to_db_id: dict[str, str],
    origin_ids: dict | None = None,
) -> int:
    saved = 0
    seen = {}
    for finding in findings:
        related_item_ids = [
            item_output_to_db_id[item_id]
            for item_id in finding.output.related_financial_item_ids
            if item_id in item_output_to_db_id
        ]
        key = (
            finding.output.category,
            " ".join(finding.output.title.casefold().split()),
            "|".join(sorted(related_item_ids)),
        )
        if key in seen:
            if origin_ids is not None:
                origin_ids[finding.output.finding_id] = seen[key]
            continue
        db_finding = FinancialFinding(
            analysis_run_id=analysis_run_id,
            category=finding.output.category,
            title=finding.output.title,
            description=finding.output.description,
            severity=finding.output.severity,
            evidence_type=finding.output.evidence_type,
            related_financial_item_ids=related_item_ids,
            absence_basis=finding.output.absence_basis.model_dump() if finding.output.absence_basis else None,
            confidence=finding.output.confidence,
            status="DRAFT",
        )
        db.add(db_finding)
        db.flush()
        seen[key] = db_finding.id
        if origin_ids is not None:
            origin_ids[finding.output.finding_id] = db_finding.id
        for citation in finding.citations:
            db.add(
                FinancialFindingCitation(
                    financial_finding_id=db_finding.id,
                    segment_id=citation.segment_id,
                    document_id=document_id,
                    document_version_id=document_version_id,
                    page_number=citation.page_number,
                    section=citation.section,
                    source_start=citation.source_start,
                    source_end=citation.source_end,
                    source_excerpt=citation.source_excerpt,
                )
            )
        saved += 1
    return saved


def save_financial_questions(
    db: Session,
    *,
    analysis_run_id: str,
    document_id: str,
    document_version_id: str,
    questions: list[VerifiedFinancialQuestion],
    item_output_to_db_id: dict[str, str],
    origin_ids: dict | None = None,
) -> int:
    saved = 0
    seen = {}
    for question in questions:
        related_item_ids = [
            item_output_to_db_id[item_id]
            for item_id in question.output.related_financial_item_ids
            if item_id in item_output_to_db_id
        ]
        key = (" ".join(question.output.question.casefold().split()), "|".join(sorted(related_item_ids)))
        if key in seen:
            if origin_ids is not None:
                origin_ids[question.output.question_id] = seen[key]
            continue
        db_question = FinancialReviewQuestion(
            analysis_run_id=analysis_run_id,
            question=question.output.question,
            rationale=question.output.rationale,
            priority=question.output.priority,
            related_financial_item_ids=related_item_ids,
            confidence=question.output.confidence,
            status="DRAFT",
        )
        db.add(db_question)
        db.flush()
        seen[key] = db_question.id
        if origin_ids is not None:
            origin_ids[question.output.question_id] = db_question.id
        for citation in question.citations:
            db.add(
                FinancialReviewQuestionCitation(
                    financial_question_id=db_question.id,
                    segment_id=citation.segment_id,
                    document_id=document_id,
                    document_version_id=document_version_id,
                    page_number=citation.page_number,
                    section=citation.section,
                    source_start=citation.source_start,
                    source_end=citation.source_end,
                    source_excerpt=citation.source_excerpt,
                )
            )
        saved += 1
    return saved


def latest_completed_financial_review(
    db: Session,
    *,
    document_id: str,
    document_version_id: str,
) -> AnalysisRun | None:
    return (
        db.query(AnalysisRun)
        .options(
            selectinload(AnalysisRun.financial_items).selectinload(FinancialItem.citations),
            selectinload(AnalysisRun.financial_findings).selectinload(FinancialFinding.citations),
            selectinload(AnalysisRun.financial_review_questions).selectinload(FinancialReviewQuestion.citations),
        )
        .filter(
            AnalysisRun.document_id == document_id,
            AnalysisRun.document_version_id == document_version_id,
            AnalysisRun.analysis_type == "FINANCIAL_REVIEW",
            AnalysisRun.status == RUN_STATUS_SUCCEEDED,
        )
        .order_by(AnalysisRun.started_at.desc())
        .first()
    )


def get_financial_review_run(db: Session, analysis_id: str) -> AnalysisRun:
    analysis = (
        db.query(AnalysisRun)
        .options(
            selectinload(AnalysisRun.ai_calls),
            selectinload(AnalysisRun.financial_items).selectinload(FinancialItem.citations),
            selectinload(AnalysisRun.financial_findings).selectinload(FinancialFinding.citations),
            selectinload(AnalysisRun.financial_review_questions).selectinload(FinancialReviewQuestion.citations),
            selectinload(AnalysisRun.human_reviews),
        )
        .filter(AnalysisRun.id == analysis_id)
        .one_or_none()
    )
    if analysis is None:
        raise FinancialReviewError("analysis_not_found", "Az elemzés nem található.", status_code=404)
    return analysis


def get_financial_items_for_analysis(db: Session, analysis_id: str) -> list[FinancialItem]:
    analysis = get_financial_review_run(db, analysis_id)
    return analysis.financial_items


def parse_decimal_amount(value: str | None) -> Decimal | None:
    if value is None:
        return None
    normalized = "".join(value.split()).replace(",", ".").replace("−", "-")
    if not re.fullmatch(r"[+-]?\d+(?:\.\d{1,2})?", normalized):
        return None
    try:
        amount = Decimal(normalized)
        if abs(amount) >= Decimal("10000000000000000"):
            return None
        return amount.quantize(Decimal("0.01")) if amount else Decimal("0.00")
    except InvalidOperation:
        return None


def comparable_financial_items(first: VerifiedFinancialItem, second: VerifiedFinancialItem) -> bool:
    if not all(
        field_proven(item, field)
        for item in (first, second)
        for field in ("amount", "financial_subject", "currency", "vat_basis", "period", "amount_type", "fiscal_year")
    ):
        return False
    if any(
        getattr(item, "economic_role", "UNCLASSIFIED")
        in (
            "EXPENSE_TOTAL",
            "UNRESOLVED_TOTAL",
            "FUNDING_SOURCE",
            "FUNDING_REQUEST",
            *SUPPORT_ROLES,
            "EXPENSE_CORRECTION",
            "REFUND_UNRESOLVED",
            "NEGATIVE_FINANCIAL_AMOUNT",
        )
        for item in (first, second)
    ):
        return False
    if first.amount is None or second.amount is None:
        return False
    first_subject = normalized_financial_subject(first.output.financial_subject)
    second_subject = normalized_financial_subject(second.output.financial_subject)
    if first_subject is None or first_subject != second_subject:
        return False
    if first.output.currency == "UNKNOWN" or first.output.currency != second.output.currency:
        return False
    if first.output.vat_basis == "UNKNOWN" or first.output.vat_basis != second.output.vat_basis:
        return False
    if first.output.period not in ("ONE_TIME", "ANNUAL") or first.output.period != second.output.period:
        return False
    if first.output.amount_type == "UNKNOWN" or first.output.amount_type != second.output.amount_type:
        return False
    if first.output.fiscal_year is None or first.output.fiscal_year != second.output.fiscal_year:
        return False
    return True


def financial_item_dedupe_key(
    item: StructuredFinancialItemOutput,
    amount: Decimal | None,
) -> tuple:
    subject = normalized_financial_subject(item.financial_subject)
    known_dimensions = (
        subject is not None
        and item.currency != "UNKNOWN"
        and item.vat_basis != "UNKNOWN"
        and item.period != "UNKNOWN"
        and item.amount_type != "UNKNOWN"
        and item.fiscal_year is not None
    )
    subject_or_statement = subject if known_dimensions else f"statement:{normalize_text(item.statement)}"
    return (
        subject_or_statement,
        str(amount) if amount is not None else "",
        item.currency,
        item.vat_basis,
        item.period,
        item.amount_type,
        str(item.fiscal_year) if item.fiscal_year is not None else "",
        normalize_text(item.funding_source or ""),
    )


def normalized_financial_subject(subject: str | None) -> str | None:
    if subject is None:
        return None
    normalized = " ".join(normalize_text(subject).split())
    return None if normalized in ("", "unknown", "ismeretlen", "nem ismert", "n/a") else normalized


def contains_funding_reference(normalized_text: str) -> bool:
    return any(word in normalized_text for word in FUNDING_REFERENCE_WORDS)


def contains_prompt_injection(text: str) -> bool:
    normalized = normalize_text(text)
    return any(word in normalized for word in PROMPT_INJECTION_WORDS)


def normalize_text(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def deterministic_id(*parts: str) -> str:
    return "det-" + sha256("|".join(parts).encode("utf-8")).hexdigest()[:32]


def dedupe_citations(citations: list[VerifiedCitation]) -> list[VerifiedCitation]:
    seen: set[tuple[str, int, int]] = set()
    deduped: list[VerifiedCitation] = []
    for citation in citations:
        if citation.identity in seen:
            continue
        seen.add(citation.identity)
        deduped.append(citation)
    return deduped


def dedupe_financial_findings(findings: list[VerifiedFinancialFinding]) -> list[VerifiedFinancialFinding]:
    seen: set[tuple[str, str, tuple[str, ...]]] = set()
    deduped: list[VerifiedFinancialFinding] = []
    for finding in findings:
        key = (
            finding.output.category,
            " ".join(finding.output.title.casefold().split()),
            tuple(sorted(finding.output.related_financial_item_ids)),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(finding)
    return deduped


def dedupe_financial_questions(questions: list[VerifiedFinancialQuestion]) -> list[VerifiedFinancialQuestion]:
    seen: set[tuple[str, tuple[str, ...]]] = set()
    deduped: list[VerifiedFinancialQuestion] = []
    for question in questions:
        key = (
            " ".join(question.output.question.casefold().split()),
            tuple(sorted(question.output.related_financial_item_ids)),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(question)
    return deduped


def valid_citation_total(
    items: list[VerifiedFinancialItem],
    findings: list[VerifiedFinancialFinding],
    questions: list[VerifiedFinancialQuestion],
) -> int:
    return (
        sum(len(item.citations) for item in items)
        + sum(len(finding.citations) for finding in findings)
        + sum(len(question.citations) for question in questions)
    )
