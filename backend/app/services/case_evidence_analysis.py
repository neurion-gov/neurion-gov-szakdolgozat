"""Case-scoped session using existing search, verifier, adapters and local authorization."""

import hashlib
import json
import time
from pathlib import Path

from fastapi import HTTPException
from pydantic import ValidationError
from pydantic_core import PydanticSerializationError
from sqlalchemy.orm import Session

from app.ai.base import AIProviderError
from app.ai.evidence_mock_request import MockContextProfile
from app.ai.evidence_ollama_request import prepare_ollama_evidence_request
from app.ai.mock_provider import MockProvider
from app.ai.qwen35_runtime import run as verify_runtime
from app.ai.schemas import CaseEvidenceAnalysisOutput, output_schema_version_for_prompt
from app.core.config import get_settings
from app.models.document import Document, utc_now
from app.prompts.case_evidence_analysis import PROMPT_VERSION, SYSTEM_INSTRUCTION, WORKFLOW_VERSION, build_user_prompt
from app.schemas.case_evidence import CaseEvidenceClaim, CaseEvidenceRequest, CaseEvidenceResult
from app.schemas.case_package_search import CaseSearchRequest
from app.services.audit import record_audit_event
from app.services.case_evidence_package import build_case_evidence_package
from app.services.case_package_search import search_case_package
from app.services.case_packages import get_package
from app.services.evidence_local import authorize_local_call, runtime_profile, save
from app.services.evidence_openai import (
    OpenAIBlocked,
    authorize_openai_call,
    capture_response_metadata,
    contains_credential,
    load_profile,
)
from app.services.evidence_package import EvidencePackageError, canonical_json
from app.services.source_retrieval import RetrievalError, query_terms

MAX_PACKAGE_BYTES = 20_000


def accept_case_proposal(db, *, result, transfer, proposal):
    """Shared strict acceptance for normal and frozen-request execution; no semantic approval."""
    output = CaseEvidenceAnalysisOutput.model_validate(proposal)
    if output.package_sha256 != transfer.sha256 or output.scope_sha256 != result.search.scope_sha256:
        return "FAILED_RESPONSE_SCOPE_MISMATCH"
    sources = {s.source_id: s for s in transfer.package.sources}
    if len({f.fact_id for f in output.facts}) != len(output.facts):
        return "FAILED_DUPLICATE_FACT_IDS"
    if any(c.source_id not in sources for f in output.facts for c in f.source_citations):
        return "FAILED_UNKNOWN_SOURCE_REFERENCE"
    rechecked = build_case_evidence_package(
        db, package_id=result.case_package_id, search_id=result.search.id, max_bytes=MAX_PACKAGE_BYTES
    )
    if rechecked.payload != transfer.payload:
        return "FAILED_SOURCE_CHANGED"
    result.claims = [
        CaseEvidenceClaim(
            **{k: v for k, v in f.model_dump().items() if k != "source_citations"},
            source_citations=[sources[key] for key in dict.fromkeys(c.source_id for c in f.source_citations)],
        )
        for f in output.facts
    ]
    partial = (
        result.search.scope_status == "PARTIAL_SCOPE"
        or result.search.has_more
        or transfer.package.status == "PARTIAL_TRANSFER"
    )
    return (
        "SUCCEEDED_EMPTY_MODEL_RESULT" if not result.claims else "SUCCEEDED_WITH_WARNINGS" if partial else "SUCCEEDED"
    )


def storage() -> Path:
    root = get_settings().upload_storage_dir / "case-evidence-sessions"
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


def run_case_evidence(
    db: Session,
    package_id: str,
    body: CaseEvidenceRequest,
    *,
    mock_provider: MockProvider | None = None,
    openai_transport=None,
) -> CaseEvidenceResult:
    if mock_provider is not None and (type(mock_provider) is not MockProvider or body.mode != "mock"):
        raise HTTPException(422, detail="Helyettesített tesztválasz csak MockProviderrel használható.")
    get_package(db, package_id)
    query_terms(body.search_query)
    if body.mode == "ollama" and not body.confirm_live:
        raise HTTPException(422, detail="Az élő generálás kifejezett megerősítést igényel.")
    if body.mode == "openai" and not body.confirm_openai:
        raise HTTPException(422, detail="Az egyszeri OpenAI-adatküldés külön hozzájárulást igényel.")
    if body.mode == "openai" and contains_credential(body.model_dump_json().encode(), get_settings().openai_api_key):
        raise HTTPException(
            422, detail="A kérés konfigurált API-kulcsot tartalmaz; mentés és küldés nélkül elutasítva."
        )
    folder = storage() / str(body.request_id)
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        raise HTTPException(409, detail="Ez az indításazonosító már felhasznált; nincs automatikus retry.") from None
    save(folder / "input.json", {**body.model_dump(mode="json"), "case_package_id": package_id})
    result = CaseEvidenceResult(
        request_id=str(body.request_id),
        case_package_id=package_id,
        question=body.question,
        search_query=body.search_query,
        search_mode=body.search_mode,
        mode=body.mode,
        created_at=utc_now(),
        outcome="RUNNING",
        calls={"search": 0, "provider": 0, "generation": 0, "retry": 0, "fallback": 0},
    )
    started = time.monotonic()

    def stop(code):
        result.outcome = code
        return result

    try:
        result.calls["search"] = 1
        search = search_case_package(
            db,
            package_id=package_id,
            body=CaseSearchRequest(
                request_id=body.request_id,
                query=body.search_query,
                search_mode=body.search_mode,
                limit=5,
            ),
        )
        result.search = search
        save(folder / "search.json", search.model_dump(mode="json"))
        transfer = build_case_evidence_package(
            db, package_id=package_id, search_id=search.id, max_bytes=MAX_PACKAGE_BYTES
        )
        result.package, result.package_sha256 = transfer.package, transfer.sha256
        (folder / "package.json").write_bytes(transfer.payload)
        if search.outcome in {"EMPTY_PACKAGE", "NO_SEARCHABLE_SOURCES"}:
            return stop("BLOCKED_" + search.outcome)
        if not search.hits:
            return stop("BLOCKED_NO_SEARCH_HITS")
        if not transfer.package.selected_hits:
            return stop("BLOCKED_NO_SOURCES_FIT")
        user = build_user_prompt(transfer, question=body.question)
        result.request_metadata = {
            "prompt_version": PROMPT_VERSION,
            "workflow_version": WORKFLOW_VERSION,
            "system_sha256": hashlib.sha256(SYSTEM_INSTRUCTION.encode()).hexdigest(),
            "output_schema_version": output_schema_version_for_prompt(PROMPT_VERSION),
            "schema_sha256": hashlib.sha256(canonical_json(CaseEvidenceAnalysisOutput.model_json_schema())).hexdigest(),
            "package_sha256": transfer.sha256,
            "scope_sha256": search.scope_sha256,
        }
        if body.mode == "mock":
            profile = MockContextProfile()
            provider = mock_provider or MockProvider(evidence_output_units=profile.reserved_output_units)
            if provider.evidence_fixture is not None:
                result.request_metadata["mock_output_origin"] = "SUBSTITUTED_TEST_DATA"
            wire = provider.prepare_evidence_request(
                system_instruction=SYSTEM_INSTRUCTION, user_input=user, prompt_version=PROMPT_VERSION
            )
            result.request_metadata.update(
                context_profile=profile.model_dump(),
                input_mock_units=len(wire.decode()),
                exact_live_tokens=None,
                sha256=hashlib.sha256(wire).hexdigest(),
                byte_size=len(wire),
            )
            (folder / "prepared-request.json").write_bytes(wire)
            if len(wire) > profile.max_request_bytes:
                return stop("BLOCKED_REQUEST_BYTE_LIMIT")
            if len(wire.decode()) + profile.reserved_output_units > profile.context_units:
                return stop("BLOCKED_MOCK_CONTEXT_LIMIT")
        elif body.mode == "openai":
            cloud_profile = load_profile()
            if body.expected_openai_profile_sha256 != cloud_profile.fingerprint():
                raise OpenAIBlocked("PROFILE_CONSENT_MISMATCH")
            if cloud_profile.purpose == "synthetic_fixture" and any(
                (document := db.get(Document, source.document_id)) is None
                or document.source_type != "synthetic_development"
                for source in transfer.package.sources
            ):
                raise OpenAIBlocked("FIXTURE_REQUIRES_SYNTHETIC_DOCUMENTS")

            def verify_scope():
                checked = build_case_evidence_package(
                    db, package_id=package_id, search_id=search.id, max_bytes=MAX_PACKAGE_BYTES
                )
                if checked.payload != transfer.payload:
                    raise OpenAIBlocked("SOURCE_SCOPE_CHANGED")

            scope = {
                "case_package_id": package_id,
                "scope_sha256": search.scope_sha256,
                "package_sha256": transfer.sha256,
                "members": [m.model_dump(mode="json") for m in search.members],
                "source_ids": [s.source_id for s in transfer.package.sources],
            }
            provider, wire, metadata = authorize_openai_call(
                user=user,
                system=SYSTEM_INSTRUCTION,
                prompt_version=PROMPT_VERSION,
                scope=scope,
                folder=folder,
                calls=result.calls,
                transport=openai_transport,
                verify_scope=verify_scope,
                profile=cloud_profile,
            )
            result.request_metadata.update(metadata)
        else:
            config, profile = runtime_profile()
            prepared = prepare_ollama_evidence_request(user_input=user, profile=profile, prompt_version=PROMPT_VERSION)
            wire = prepared.payload
            result.request_metadata.update(prepared.metadata(profile))
            if prepared.stop_code != "UNVERIFIED_PROVIDER_CONTEXT":
                return stop("BLOCKED_" + prepared.stop_code)
            permit = authorize_local_call(
                payload=wire,
                profile=profile,
                config=config,
                folder=folder,
                calls=result.calls,
                prompt_version=PROMPT_VERSION,
                authorization_id=result.request_id,
                verify_runtime=verify_runtime,
            )
            provider = permit.bind(profile.provider())
        result.request_metadata.update(
            sha256=hashlib.sha256(wire).hexdigest(),
            byte_size=len(wire),
            provider=provider.provider_name,
            model=provider.model_name,
        )
        (folder / "prepared-request.json").write_bytes(wire)
        result.calls["provider"] = 1
        response = provider.structured_generate(
            system_instruction=SYSTEM_INSTRUCTION, user_input=user, prompt_version=PROMPT_VERSION
        )
        if body.mode == "openai":
            capture_response_metadata(folder, result.request_metadata)
            if result.request_metadata.get("returned_model") not in cloud_profile.allowed_response_models:
                return stop("FAILED_RETURNED_MODEL_MISMATCH")
            if result.request_metadata.get("provider_limit_violation"):
                return stop("FAILED_PROVIDER_LIMIT")
        result.request_metadata["usage"] = {
            "input_tokens": response.usage.input_tokens,
            "output_tokens": response.usage.output_tokens,
            "total_tokens": response.usage.total_tokens,
        }
        if body.mode == "ollama":
            result.request_metadata["single_use_consumed"] = permit.consumed
            result.request_metadata["runtime_check"] = (
                permit.runtime_check.model_dump(mode="json") if permit.runtime_check else None
            )
        proposal = response.output.model_dump(warnings="error")
        save(folder / "model-proposal.json", proposal)
        return stop(accept_case_proposal(db, result=result, transfer=transfer, proposal=proposal))
    except OpenAIBlocked as exc:
        result.error = str(exc)
        return stop("BLOCKED_OPENAI_" + exc.code)
    except (EvidencePackageError, RetrievalError) as exc:
        result.error = str(exc)
        return stop("FAILED_SOURCE_CHANGED" if result.calls["provider"] else "BLOCKED_" + exc.code)
    except AIProviderError as exc:
        result.error = exc.user_message
        return stop("FAILED_" + exc.error_code)
    except (ValidationError, PydanticSerializationError, AttributeError, TypeError) as exc:
        result.error = str(exc)
        return stop("FAILED_RESPONSE_SCHEMA_INVALID")
    except Exception as exc:
        db.rollback()
        result.error = str(exc)
        return stop("BLOCKED_LOCAL_PREREQUISITE")
    finally:
        if body.mode == "openai":
            capture_response_metadata(folder, result.request_metadata)
        result.duration_ms = int((time.monotonic() - started) * 1000)
        if result.outcome == "RUNNING":
            result.outcome = "FAILED_INTERRUPTED"
        if result.outcome.startswith(("BLOCKED_", "FAILED_")):
            result.claims = []
        save(folder / "result.json", result.model_dump(mode="json"))
        record_audit_event(
            db,
            event_type="case_evidence_completed",
            status=result.outcome,
            context={
                "case_package_id": package_id,
                "request_id": result.request_id,
                "search_id": result.search.id if result.search else None,
                "package_sha256": result.package_sha256,
                "mode": result.mode,
                "claims": len(result.claims),
            },
        )
        db.commit()


def read_case_evidence(package_id: str, session_id: str) -> CaseEvidenceResult:
    path = storage() / session_id / "result.json"
    if not path.exists():
        raise HTTPException(404, detail="Nincs lezárt próba; nem indítottunk új elemzést.")
    try:
        result = CaseEvidenceResult.model_validate_json(path.read_bytes())
    except ValidationError as exc:
        raise HTTPException(409, detail="A mentett próba sérült.") from exc
    if result.request_id != session_id or result.case_package_id != package_id:
        raise HTTPException(404, detail="Másik ügycsomag próbája.")
    if result.search and (result.search.id != session_id or result.search.case_package_id != package_id):
        raise HTTPException(409, detail="A mentett keresési hatókör eltér.")
    if (
        result.package
        and hashlib.sha256(canonical_json(result.package.model_dump(mode="json"))).hexdigest() != result.package_sha256
    ):
        raise HTTPException(409, detail="A mentett bizonyítékcsomag eltér.")
    if result.package:
        provenance = result.package.search
        if (
            not result.search
            or provenance.search_id != result.search.id
            or provenance.case_package_id != package_id
            or provenance.scope_sha256 != result.search.scope_sha256
            or provenance.response_sha256
            != hashlib.sha256(canonical_json(result.search.model_dump(mode="json"))).hexdigest()
        ):
            raise HTTPException(409, detail="A mentett csomag és keresés eredete eltér.")
        sources = {s.source_id: s for s in result.package.sources}
        if any(sources.get(c.source_id) != c for f in result.claims for c in f.source_citations):
            raise HTTPException(409, detail="A mentett állítás forrása eltér a csomagtól.")
    elif result.claims:
        raise HTTPException(409, detail="A mentett állításokhoz nincs bizonyítékcsomag.")
    if result.mode == "openai":
        folder = path.parent
        try:
            for name, field in (
                ("sent-request.json", "sent_request_sha256"),
                ("raw-response.json", "raw_response_sha256"),
            ):
                if (
                    field in result.request_metadata
                    and hashlib.sha256((folder / name).read_bytes()).hexdigest() != result.request_metadata[field]
                ):
                    raise ValueError("Saved cloud evidence differs")
            if "sent_request_sha256" in result.request_metadata:
                grant = json.loads((folder / "authorization.json").read_bytes())
                authorization_sha = grant.pop("authorization_sha256")
                if (
                    hashlib.sha256(canonical_json(grant)).hexdigest() != authorization_sha
                    or authorization_sha != result.request_metadata["authorization_sha256"]
                    or (folder / "authorization.consumed").read_text() != authorization_sha
                    or grant["request_sha256"] != result.request_metadata["sha256"]
                    or grant["data_scope"] != result.request_metadata["data_scope"]
                    or grant["data_scope"]["package_sha256"] != result.package_sha256
                    or (folder / "prepared-request.json").read_bytes() != (folder / "sent-request.json").read_bytes()
                ):
                    raise ValueError("Cloud authorization binding differs")
        except (ValueError, OSError, KeyError) as exc:
            raise HTTPException(409, detail="A mentett OpenAI-kérés vagy engedély eltér.") from exc
    return result
