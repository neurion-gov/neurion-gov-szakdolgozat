"""Mock integration and blocked Ollama preflight using the shared run and source checks."""

import hashlib
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError
from pydantic_core import PydanticSerializationError
from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.ai.evidence_mock_request import MockContextProfile
from app.ai.evidence_ollama_request import WORKFLOW_VERSION as OLLAMA_PREFLIGHT_WORKFLOW_VERSION
from app.ai.evidence_ollama_request import OllamaEvidencePreflight, prepare_ollama_evidence_request
from app.ai.mock_provider import MockProvider
from app.ai.ollama_context import RuntimeIdentity, RuntimeTokenCheck
from app.ai.ollama_once import SingleUseOllamaCall
from app.ai.schemas import EvidenceAnalysisOutput, output_schema_version_for_prompt
from app.core.config import get_settings
from app.models.document import Fact, FactCitation
from app.prompts.evidence_analysis import PROMPT_VERSION, SYSTEM_INSTRUCTION, WORKFLOW_VERSION, build_user_prompt
from app.schemas.retrieval import SegmentSearchResponse
from app.services.analysis_pipeline import (
    AnalysisPipelineError,
    ReadyDocument,
    begin_analysis_run,
    complete_analysis_run,
    fail_analysis_run,
    get_document_for_analysis,
    run_provider_call,
)
from app.services.audit import record_audit_event
from app.services.evidence_package import EvidencePackageError, EvidenceTransfer, build_evidence_package, canonical_json
from app.services.source_retrieval import RetrievalError, scoped_version


def digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class PreparedEvidenceRequest:
    # Exact adapter JSON; mock units are absent for an Ollama preflight.
    payload: bytes
    input_mock_units: int | None = None
    reserved_output_mock_units: int | None = None

    @property
    def sha256(self) -> str:
        return digest(self.payload)


@dataclass(frozen=True)
class EvidenceAnalysisExecution:
    analysis_run_id: str
    outcome: str
    transfer: EvidenceTransfer | None = None
    request: PreparedEvidenceRequest | None = None
    output: EvidenceAnalysisOutput | None = None
    fact_ids: tuple[str, ...] = ()
    # Structured provider proposal, not an HTTP-response capture; never put into audit logs.
    proposal_payload: bytes | None = None
    human_review_required: bool = True
    semantic_support_verified: bool = False
    calculation_eligible: bool = False


def analyze_retrieved_evidence(
    db: Session,
    response: SegmentSearchResponse,
    *,
    document_id: str,
    document_version_id: str,
    max_package_bytes: int = 20_000,
    profile: MockContextProfile | None = None,
    provider: AIProvider | None = None,
    ollama_preflight: OllamaEvidencePreflight | None = None,
    ollama_token_check: RuntimeTokenCheck | None = None,
    ollama_runtime_identity: RuntimeIdentity | None = None,
    ollama_once: SingleUseOllamaCall | None = None,
    question: str | None = None,
) -> EvidenceAnalysisExecution:
    """Mock default; Ollama requires a separate exact-request, single-use guard."""
    conflicting_profiles = profile is not None and ollama_preflight is not None
    profile = profile or MockContextProfile()
    conflicting_provider = provider is not None and ollama_preflight is not None
    provider = (
        provider
        if provider is not None
        else ollama_preflight.provider()
        if ollama_preflight is not None
        else MockProvider(evidence_output_units=profile.reserved_output_units)
    )
    if ollama_once is not None and ollama_preflight is not None and not conflicting_provider:
        provider = ollama_once.bind(provider)
    version = scoped_version(db, document_id=document_id, document_version_id=document_version_id)
    # Keep the shared scope validator's canonical IDs throughout request binding and storage.
    document_id, document_version_id = version.document_id, version.id
    document = get_document_for_analysis(db, document_id)
    context = begin_analysis_run(
        db,
        ReadyDocument(get_settings(), document, version),
        analysis_type="SOURCE_EVIDENCE_ANALYSIS",
        workflow_version="source_evidence_ollama_once_v1"
        if ollama_once is not None
        else OLLAMA_PREFLIGHT_WORKFLOW_VERSION
        if ollama_preflight is not None
        else WORKFLOW_VERSION,
        prompt_version=PROMPT_VERSION,
        started_event_type="evidence_analysis_started",
        failure_event_type="evidence_analysis_failed",
        provider_factory=lambda _: provider,
    )
    run = context.analysis_run
    transfer = None
    prepared = None
    proposal_payload = None

    def annotate(values):
        run.settings_snapshot = {**(run.settings_snapshot or {}), **values}

    def stop(code: str, *, failed=False):
        fail_analysis_run(run, context.started_at, code, "A forráscsomag elemzése nem fejeződött be.")
        annotate({"transfer_outcome": code, "accepted_result_count": 0})
        record_audit_event(
            db,
            document_id=document_id,
            event_type="evidence_analysis_stopped",
            status="FAILED",
            message=f"analysis_id={run.id}; error_code={code}",
        )
        db.commit()
        return EvidenceAnalysisExecution(
            run.id, ("FAILED_" if failed else "BLOCKED_") + code, transfer, prepared, proposal_payload=proposal_payload
        )

    annotate(
        {
            "human_review_required": True,
            "semantic_support_verified": False,
            "calculation_eligible": False,
            "live_provider_context_verified": False,
            "citation_resolution_version": "evidence_package_source_ids_v1",
        }
    )
    if ollama_preflight is not None:
        annotate({"ai_request_timeout_seconds": ollama_preflight.timeout_seconds})
    try:
        transfer = build_evidence_package(
            db, response, document_id=document_id, document_version_id=document_version_id, max_bytes=max_package_bytes
        )
    except (EvidencePackageError, RetrievalError) as exc:
        return stop(exc.code)
    package = transfer.package
    annotate(
        {
            "evidence_package": {
                "sha256": transfer.sha256,
                "version": package.package_version,
                "byte_size": transfer.byte_size,
                "status": package.status,
                "document_id": document_id,
                "document_version_id": document_version_id,
                "search_mode": package.search.search_mode,
                "retrieval_version": package.search.retrieval_version,
                "query_sha256": digest(package.search.query.encode("utf-8")),
                "search_response_sha256": package.search.response_sha256,
                "partial_transfer": package.status == "PARTIAL_TRANSFER",
                "search_has_more": package.search.has_more,
                "source_catalog": [
                    {
                        **{k: v for k, v in s.model_dump().items() if k not in {"exact_text", "section"}},
                        "text_sha256": digest(s.exact_text.encode("utf-8")),
                    }
                    for s in package.sources
                ],
            },
        }
    )
    if package.status == "NO_SEARCH_HITS":
        return stop("NO_SEARCH_HITS")
    if not package.selected_hits or not package.sources:
        return stop("NO_SOURCES_FIT")
    if ollama_preflight is None and (
        ollama_token_check is not None or ollama_runtime_identity is not None or ollama_once is not None
    ):
        return stop("OLLAMA_PREFLIGHT_CONFIGURATION_CONFLICT")
    if ollama_preflight is not None:
        # No injected provider or mock budget may act as a live-context certificate.
        if conflicting_profiles or conflicting_provider:
            return stop("OLLAMA_PREFLIGHT_CONFIGURATION_CONFLICT")
        check = prepare_ollama_evidence_request(
            user_input=build_user_prompt(transfer, question=question),
            profile=ollama_preflight,
            runtime_check=ollama_token_check,
            current_identity=ollama_runtime_identity,
        )
        prepared = PreparedEvidenceRequest(check.payload)
        annotate(
            {
                "prepared_request": {
                    **check.metadata(ollama_preflight),
                    "prompt_version": PROMPT_VERSION,
                    "system_sha256": digest(SYSTEM_INSTRUCTION.encode("utf-8")),
                    "output_schema_version": output_schema_version_for_prompt(PROMPT_VERSION),
                    "output_schema_sha256": digest(canonical_json(EvidenceAnalysisOutput.model_json_schema())),
                }
            }
        )
        if ollama_once is None:
            return stop(check.stop_code)
        if ollama_token_check is not None or ollama_runtime_identity is not None:
            return stop("SINGLE_USE_REQUIRES_FRESH_VERIFICATION")
        if check.stop_code != "UNVERIFIED_PROVIDER_CONTEXT" or check.payload != ollama_once.expected_payload:
            return stop(check.stop_code if check.stop_code != "UNVERIFIED_PROVIDER_CONTEXT" else "REQUEST_CHANGED")
        annotate({"single_use_authorization_id": ollama_once.authorization_id})
    # An arbitrary provider cannot certify itself with a mock name/profile. This
    # opt-in route has no implemented, verified live tokenizer/template contract.
    if ollama_preflight is None and type(provider) is not MockProvider:
        return stop("UNVERIFIED_PROVIDER_CONTEXT")
    user_input = build_user_prompt(transfer, question=question)
    if ollama_preflight is None:
        if provider.evidence_output_units != profile.reserved_output_units:
            return stop("MOCK_PROFILE_MISMATCH")
        wire = provider.prepare_evidence_request(
            system_instruction=SYSTEM_INSTRUCTION, user_input=user_input, prompt_version=PROMPT_VERSION
        )
        prepared = PreparedEvidenceRequest(wire, len(wire.decode("utf-8")), profile.reserved_output_units)
        annotate(
            {
                "prepared_request": {
                    "sha256": prepared.sha256,
                    "byte_size": len(wire),
                    "system_sha256": digest(SYSTEM_INSTRUCTION.encode("utf-8")),
                    "prompt_version": PROMPT_VERSION,
                    "output_schema_version": output_schema_version_for_prompt(PROMPT_VERSION),
                    "output_schema_sha256": digest(canonical_json(EvidenceAnalysisOutput.model_json_schema())),
                    "context_profile": profile.model_dump(),
                    "input_mock_units": prepared.input_mock_units,
                    "required_mock_units": prepared.input_mock_units + profile.reserved_output_units,
                    "exact_live_token_count": None,
                    "live_template_verified": False,
                },
            }
        )
        if len(wire) > profile.max_request_bytes:
            return stop("REQUEST_BYTE_LIMIT")
        if prepared.input_mock_units + profile.reserved_output_units > profile.context_units:
            return stop("MOCK_CONTEXT_LIMIT")

    def record_single_use_check():
        if ollama_once is not None:
            annotate({"single_use_consumed": ollama_once.consumed})
            annotate(
                {
                    "single_use_dispatch": {
                        "scope": "EXACT_REQUEST_ONLY",
                        "maximum_http_attempts": 1,
                        "fresh_verification_passed": ollama_once.runtime_check is not None,
                        "general_live_route_enabled": False,
                    }
                }
            )
            if ollama_once.runtime_check is not None:
                fresh = prepare_ollama_evidence_request(
                    user_input=user_input,
                    profile=ollama_preflight,
                    runtime_check=ollama_once.runtime_check,
                    current_identity=ollama_once.current_identity,
                )
                annotate({"dispatch_runtime_verification": fresh.metadata(ollama_preflight)})

    try:
        result = run_provider_call(
            db,
            context,
            system_instruction=SYSTEM_INSTRUCTION,
            user_input=user_input,
            prompt_version=PROMPT_VERSION,
            batch_sequence=1,
            error_type=AnalysisPipelineError,
        )
    except AnalysisPipelineError as exc:
        record_single_use_check()
        return stop(exc.error_code, failed=True)
    record_single_use_check()
    try:
        # Revalidate at the trust boundary, including externally injected mock responses.
        # Treat a damaged typed adapter result as an error, not a warning whose
        # behavior changes with the process-wide warnings policy.
        proposal = (
            result.output.model_dump(warnings="error")
            if isinstance(result.output, BaseModel)
            else result.output.model_dump()
        )
        proposal_payload = canonical_json(proposal)
        annotate({"response_sha256": digest(proposal_payload)})
        output = EvidenceAnalysisOutput.model_validate(proposal)
    except (ValidationError, PydanticSerializationError, AttributeError, TypeError, ValueError):
        return stop("RESPONSE_SCHEMA_INVALID", failed=True)
    if output.package_sha256 != transfer.sha256 or output.document_version_id != document_version_id:
        return stop("RESPONSE_SCOPE_MISMATCH", failed=True)
    sources = {s.source_id: s for s in package.sources}
    if len({f.fact_id for f in output.facts}) != len(output.facts):
        return stop("DUPLICATE_FACT_IDS", failed=True)
    invalid = [
        {"model_fact_id": f.fact_id, "source_id": c.source_id}
        for f in output.facts
        for c in f.source_citations
        if c.source_id not in sources
    ]
    if invalid:
        run.invalid_citation_count = len(invalid)
        annotate({"rejected_source_references": invalid})
        return stop("UNKNOWN_SOURCE_REFERENCE", failed=True)
    # Reuse the package verifier rather than a second, weaker source checker.
    try:
        rechecked = build_evidence_package(
            db, response, document_id=document_id, document_version_id=document_version_id, max_bytes=max_package_bytes
        )
    except (EvidencePackageError, RetrievalError):
        return stop("SOURCE_CHANGED", failed=True)
    if rechecked.payload != transfer.payload:
        return stop("SOURCE_CHANGED", failed=True)
    saved = []
    origins = []
    for candidate in output.facts:
        fact = Fact(
            analysis_run_id=run.id,
            category=candidate.category,
            statement=candidate.statement,
            normalized_value=candidate.normalized_value,
            value_type=candidate.value_type,
            confidence=candidate.confidence,
            status="DRAFT",
        )
        for key in dict.fromkeys(c.source_id for c in candidate.source_citations):
            source = sources[key]
            fact.citations.append(
                FactCitation(
                    document_id=document_id,
                    document_version_id=document_version_id,
                    segment_id=source.segment_id,
                    page_number=source.page_number,
                    section=source.section,
                    source_start=source.source_start,
                    source_end=source.source_end,
                    source_excerpt=source.exact_text,
                )
            )
        db.add(fact)
        saved.append(fact)
    db.flush()
    for candidate, fact in zip(output.facts, saved, strict=True):
        origins.append(
            {
                "model_fact_id": candidate.fact_id,
                "stored_fact_id": fact.id,
                "source_ids": [c.source_id for c in candidate.source_citations],
                "status": "DRAFT",
                "human_review": "UNREVIEWED",
                "semantic_support_verified": False,
                "calculation_eligible": False,
            }
        )
    outcome = "SUCCEEDED_DRAFTS" if saved else "SUCCEEDED_EMPTY_MODEL_RESULT"
    annotate({"transfer_outcome": outcome, "accepted_result_count": len(saved), "result_origins": origins})
    complete_analysis_run(
        db,
        context,
        completed_event_type="evidence_analysis_completed",
        result_count_field="fact_count",
        result_count=len(saved),
        result_message_key="draft_proposals",
        valid_citation_count=sum(len(f.citations) for f in saved),
        invalid_citation_count=0,
        completion_status="SUCCEEDED_WITH_WARNINGS"
        if package.status == "PARTIAL_TRANSFER" or package.search.has_more
        else "SUCCEEDED",
    )
    return EvidenceAnalysisExecution(
        run.id, outcome, transfer, prepared, output, tuple(f.id for f in saved), proposal_payload=proposal_payload
    )
