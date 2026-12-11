"""Append-only review of exactly what a saved analyzer received. No retrieval."""

import hashlib
import json
import time
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException
from pydantic import ValidationError
from pydantic_core import PydanticSerializationError
from sqlalchemy.orm import Session

from app.ai.base import AIProviderError
from app.ai.evidence_mock_request import MockContextProfile
from app.ai.evidence_ollama_request import prepare_ollama_evidence_request
from app.ai.mock_provider import MockProvider
from app.ai.ollama_context import RuntimeTokenCheck
from app.ai.qwen35_runtime import run as verify_runtime
from app.ai.schemas import CaseEvidenceAIReviewOutput, output_schema_for_prompt, output_schema_version_for_prompt
from app.core.config import get_settings
from app.models.document import Document, utc_now
from app.prompts.case_evidence_ai_review import (
    LEGACY_PROMPT_VERSION,
    PROMPT_VERSION,
    SYSTEM_INSTRUCTION,
    WORKFLOW_VERSION,
    system_instruction_for_prompt,
)
from app.schemas.case_evidence_ai_review import (
    AIReviewRequest,
    CaseAIReviewContext,
    CaseAIReviewRecord,
    OllamaAIReviewRequest,
    OpenAIAIReviewRequest,
)
from app.schemas.case_evidence_review import ReviewBinding
from app.services.audit import record_audit_event
from app.services.case_evidence_analysis import read_case_evidence
from app.services.case_evidence_analysis import storage as analysis_storage
from app.services.case_evidence_package import build_case_evidence_package
from app.services.evidence_local import authorize_local_call, runtime_profile, save
from app.services.evidence_openai import (
    OpenAIBlocked,
    OpenAIProfile,
    authorize_openai_call,
    capture_response_metadata,
    contains_credential,
    load_profile,
)
from app.services.evidence_package import canonical_json


class ReviewInputError(ValueError):
    pass


class ReviewReferenceError(ValueError):
    pass


class ReviewRuntimeError(ValueError):
    pass


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def storage(session_id: str) -> Path:
    return get_settings().upload_storage_dir / "case-evidence-ai-reviews" / str(UUID(session_id))


def bound_result(package_id, session_id):
    path = analysis_storage() / session_id / "result.json"
    result = read_case_evidence(package_id, session_id)
    raw = path.read_bytes()
    if json.loads(raw) != result.model_dump(mode="json"):
        raise HTTPException(409, detail="Az eredeti elemzés a betöltés közben megváltozott.")
    return result, ReviewBinding(
        case_package_id=package_id,
        session_id=session_id,
        result_sha256=digest(raw),
        package_sha256=result.package_sha256,
        scope_sha256=result.search.scope_sha256 if result.search else None,
        members=result.search.members if result.search else [],
    )


def capture_input(result, binding, db: Session | None = None, *, prompt_version: str = PROMPT_VERSION):
    system_instruction_for_prompt(prompt_version)
    folder = analysis_storage() / result.request_id
    if not result.package or not result.search or not result.package.sources or not result.package.selected_hits:
        raise ReviewInputError("Nincs az elemzőnek átadott, ellenőrizhető bizonyítékcsomag.")
    if not result.question.strip() or len({c.fact_id for c in result.claims}) != len(result.claims):
        raise ReviewInputError("Az eredeti kérdés vagy állításazonosítás hibás.")
    try:
        package_raw = (folder / "package.json").read_bytes()
        wire = (folder / "prepared-request.json").read_bytes()
        messages = json.loads(wire)["messages"]
        users = [m["content"] for m in messages if m["role"] == "user"]
        if len(users) != 1:
            raise ValueError("Ambiguous analyzer user message")
        sent = json.loads(users[0])
        if (
            digest(package_raw) != result.package_sha256
            or json.loads(package_raw) != result.package.model_dump(mode="json")
            or digest(wire) != result.request_metadata.get("sha256")
            or sent["question"] != result.question
            or sent["package_sha256"] != result.package_sha256
            or sent["scope_sha256"] != result.search.scope_sha256
            or sent["evidence_package"] != result.package.model_dump(mode="json")
        ):
            raise ValueError("Analyzer input mismatch")
        if db is not None:
            checked = build_case_evidence_package(
                db, package_id=result.case_package_id, search_id=result.search.id, max_bytes=result.package.max_bytes
            )
            if checked.payload != package_raw:
                raise ValueError("Original sources changed")
    except Exception as exc:
        raise ReviewInputError("Az elemző tényleges kérése vagy eredeti csomagforrása nem ellenőrizhető.") from exc
    data = {
        "content_kind": "UNTRUSTED_REVIEW_DATA",
        "absence_scope": "SUPPLIED_RESPONSE_AND_PACKAGE_ONLY",
        "binding": binding.model_dump(mode="json"),
        "analyzer_request_sha256": digest(wire),
        "analyzer_prompt_version": result.request_metadata.get("prompt_version"),
        "analyzer_outcome": result.outcome,
        "question": result.question,
        "evidence_package": sent["evidence_package"],
        "claims": [claim.model_dump(mode="json") for claim in result.claims],
    }
    if prompt_version == PROMPT_VERSION:
        data["claim_reference_options"] = {
            claim.fact_id: {
                "allowed_related_fact_ids": [c.fact_id for c in result.claims if c.fact_id != claim.fact_id],
                "allowed_source_ids": [c.source_id for c in claim.source_citations],
            }
            for claim in result.claims
        }
    data["review_input_sha256"] = digest(canonical_json(data))
    return data


def validate_proposal(proposal: CaseEvidenceAIReviewOutput, result, input_sha):
    if proposal.review_input_sha256 != input_sha:
        raise ReviewReferenceError("Az ellenőrzési javaslat másik bemenethez tartozik.")
    claims = {c.fact_id: c for c in result.claims}
    sources = {s.source_id for s in result.package.sources}
    if len(proposal.claim_reviews) != len(claims) or {c.fact_id for c in proposal.claim_reviews} != set(claims):
        raise ReviewReferenceError("Minden eredeti állítást pontosan egyszer kell vizsgálni.")

    def references(refs, allowed):
        ids = [r.source_id for r in refs]
        if len(ids) != len(set(ids)) or not set(ids).issubset(allowed):
            raise ReviewReferenceError("Idegen, ismételt vagy nem saját forráshivatkozás.")
        return set(ids)

    for review in proposal.claim_reviews:
        own = {s.source_id for s in claims[review.fact_id].source_citations}
        if references(review.source_citations, own) != own:
            raise ReviewReferenceError("Az állítás összes saját forrását vizsgálni kell.")
        for concern in review.concerns:
            references(concern.source_citations, own)
            if not set(concern.related_fact_ids).issubset(set(claims) - {review.fact_id}):
                raise ReviewReferenceError("Idegen vagy önmagára mutató kapcsolódó állítás.")
            if concern.category == "DUPLICATION" and not concern.related_fact_ids:
                raise ReviewReferenceError("Ismétlésjelzéshez másik eredeti állításazonosító kell.")
    parts, ranges = set(), set()
    for part in proposal.question_parts:
        span = (part.question_start, part.question_end)
        if part.part_id in parts or span in ranges or not 0 <= span[0] < span[1] <= len(result.question):
            raise ReviewReferenceError("Hibás vagy ismételt kérdésrész-hivatkozás.")
        parts.add(part.part_id)
        ranges.add(span)
        references(part.source_citations, sources)
        if len(set(part.related_fact_ids)) != len(part.related_fact_ids) or not set(part.related_fact_ids).issubset(
            claims
        ):
            raise ReviewReferenceError("A kérdésrész idegen állításra hivatkozik.")


def run_review(db: Session, package_id: str, session_id: str, body: AIReviewRequest, *, provider=None):
    return _run_review(db, package_id, session_id, body, mode="mock", provider=provider)


def run_ollama_review(db: Session, package_id: str, session_id: str, body: OllamaAIReviewRequest):
    if body.confirm_live is not True:
        raise HTTPException(422, detail="Az élő MI-ellenőrzés külön, egyszeri megerősítést igényel.")
    return _run_review(db, package_id, session_id, body, mode="ollama")


def load_review_profile():
    return load_profile(env_name="EVIDENCE_REVIEW_OPENAI_CONFIG")


def review_data_scope(binding, data):
    return {
        "purpose": "CASE_EVIDENCE_AI_REVIEW",
        "binding": binding.model_dump(mode="json"),
        "review_input_sha256": data["review_input_sha256"],
        "analyzer_request_sha256": data["analyzer_request_sha256"],
        "fact_ids": [c["fact_id"] for c in data["claims"]],
        "source_ids": [s["source_id"] for s in data["evidence_package"]["sources"]],
    }


def run_openai_review(db: Session, package_id: str, session_id: str, body: OpenAIAIReviewRequest, *, transport=None):
    if body.confirm_openai is not True:
        raise HTTPException(422, detail="Az OpenAI-ellenőrzés saját egyszeri adatküldési hozzájárulást igényel.")
    return _run_review(db, package_id, session_id, body, mode="openai", transport=transport)


def _run_review(
    db: Session, package_id: str, session_id: str, body: AIReviewRequest, *, mode: str, provider=None, transport=None
):
    original, binding = bound_result(package_id, session_id)
    if body.expected_result_sha256 != binding.result_sha256:
        raise HTTPException(409, detail="Másik vagy megváltozott elemzés; nem indult MI-ellenőrzés.")
    if provider is not None and (mode != "mock" or type(provider) is not MockProvider):
        raise HTTPException(422, detail="Ezen az útvonalon kizárólag MockProvider használható.")
    if provider is not None and provider.review_fixture is not None:
        if not original.package or any(
            (document := db.get(Document, s.document_id)) is None or document.source_type != "synthetic_development"
            for s in original.package.sources
        ):
            raise HTTPException(422, detail="Helyettesített tesztválasz csak szintetikus iraton használható.")
    folder = storage(session_id) / str(body.request_id)
    folder.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        raise HTTPException(409, detail="Az ellenőrzésazonosító már felhasznált; nincs retry.") from None
    record = CaseAIReviewRecord(
        review_id=str(body.request_id),
        binding=binding,
        recorded_at=utc_now(),
        outcome="RUNNING",
        mode=mode,
        proposal_origin="MODEL_OUTPUT" if mode in {"ollama", "openai"} else "MOCK_PLACEHOLDER",
    )
    started, permit = time.monotonic(), None
    save(folder / "dispatch.json", {"mode": mode, "request": body.model_dump(mode="json")})
    try:
        data = capture_input(original, binding, db)
        if mode == "openai" and contains_credential(canonical_json(data), get_settings().openai_api_key):
            raise OpenAIBlocked("SECRET_IN_REQUEST")
        record.review_input_sha256 = data["review_input_sha256"]
        record.analyzer_request_sha256 = data["analyzer_request_sha256"]
        record.sources = {s.source_id: s for s in original.package.sources}
        save(folder / "input.json", data)
        user = canonical_json(data).decode()
        record.request_metadata = {
            "dispatch_version": "case_evidence_ai_review_dispatch_v1",
            "prompt_version": PROMPT_VERSION,
            "workflow_version": WORKFLOW_VERSION,
            "output_schema_version": output_schema_version_for_prompt(PROMPT_VERSION),
            "system_sha256": digest(SYSTEM_INSTRUCTION.encode()),
            "schema_sha256": digest(canonical_json(output_schema_for_prompt(PROMPT_VERSION).model_json_schema())),
        }
        blocked = False
        if mode == "mock":
            provider = provider or MockProvider(evidence_output_units=16384)
            profile = MockContextProfile(reserved_output_units=provider.evidence_output_units)
            record.proposal_origin = (
                "SUBSTITUTED_SYNTHETIC_FIXTURE" if provider.review_fixture is not None else "MOCK_PLACEHOLDER"
            )
            wire = provider.prepare_evidence_request(
                system_instruction=SYSTEM_INSTRUCTION, user_input=user, prompt_version=PROMPT_VERSION
            )
            record.request_metadata.update(
                context_profile=profile.model_dump(), input_mock_units=len(wire.decode()), exact_live_tokens=None
            )
            with (folder / "prepared-request.json").open("xb") as stream:
                stream.write(wire)
            if (
                len(wire) > profile.max_request_bytes
                or len(wire.decode()) + profile.reserved_output_units > profile.context_units
            ):
                record.outcome, blocked = "BLOCKED_MOCK_CONTEXT_LIMIT", True
        elif mode == "openai":
            cloud_profile = load_review_profile()
            if body.expected_openai_profile_sha256 != cloud_profile.fingerprint():
                raise OpenAIBlocked("PROFILE_CONSENT_MISMATCH")
            if cloud_profile.purpose == "synthetic_fixture" and any(
                (document := db.get(Document, s.document_id)) is None or document.source_type != "synthetic_development"
                for s in original.package.sources
            ):
                raise OpenAIBlocked("FIXTURE_REQUIRES_SYNTHETIC_DOCUMENTS")

            def verify_scope():
                current, current_binding = bound_result(package_id, session_id)
                if current_binding != binding or capture_input(current, current_binding, db) != data:
                    raise OpenAIBlocked("REVIEW_SCOPE_CHANGED")

            provider, wire, metadata = authorize_openai_call(
                user=user,
                system=SYSTEM_INSTRUCTION,
                prompt_version=PROMPT_VERSION,
                scope=review_data_scope(binding, data),
                folder=folder,
                calls=record.calls,
                transport=transport,
                verify_scope=verify_scope,
                profile=cloud_profile,
                profile_loader=load_review_profile,
            )
            record.request_metadata.update(metadata)
        else:
            try:
                config, profile = runtime_profile()
                prepared = prepare_ollama_evidence_request(
                    user_input=user, profile=profile, prompt_version=PROMPT_VERSION
                )
                wire = prepared.payload
                record.request_metadata.update(prepared.metadata(profile))
                record.request_metadata.update(model=profile.model_name, provider="ollama")
                # Save even blocked bytes, but never issue a permit for them.
                with (folder / "prepared-request.json").open("xb") as stream:
                    stream.write(wire)
                if prepared.stop_code != "UNVERIFIED_PROVIDER_CONTEXT":
                    record.outcome, blocked = "BLOCKED_" + prepared.stop_code, True
                else:
                    permit = authorize_local_call(
                        payload=wire,
                        profile=profile,
                        config=config,
                        folder=folder,
                        calls=record.calls,
                        prompt_version=PROMPT_VERSION,
                        authorization_id=record.review_id,
                        verify_runtime=verify_runtime,
                    )
                    provider = permit.bind(profile.provider())
            except Exception as exc:
                save(folder / "runtime-error.json", {"type": type(exc).__name__, "message": str(exc)})
                raise ReviewRuntimeError(
                    "Az ellenőrző saját friss runtime-/tokenellenőrzése sikertelen; nincs generálás."
                ) from exc
        record.request_metadata.update(request_sha256=digest(wire), request_bytes=len(wire), provider=mode)
        if provider is not None:
            record.request_metadata["model"] = provider.model_name
        if not blocked:
            record.calls["provider"] = 1
            response = provider.structured_generate(
                system_instruction=SYSTEM_INSTRUCTION, user_input=user, prompt_version=PROMPT_VERSION
            )
            if mode == "openai":
                capture_response_metadata(folder, record.request_metadata)
                if record.request_metadata.get("returned_model") not in cloud_profile.allowed_response_models:
                    raise OpenAIBlocked("RETURNED_MODEL_MISMATCH")
                if record.request_metadata.get("provider_limit_violation"):
                    raise OpenAIBlocked("PROVIDER_LIMIT")
            record.request_metadata["usage"] = {
                "input_tokens": response.usage.input_tokens,
                "output_tokens": response.usage.output_tokens,
                "total_tokens": response.usage.total_tokens,
            }
            raw = response.output.model_dump(mode="json", warnings="error")
            save(folder / "model-proposal.json", raw)
            proposal = CaseEvidenceAIReviewOutput.model_validate(raw)
            validate_proposal(proposal, original, record.review_input_sha256)
            current, current_binding = bound_result(package_id, session_id)
            if current_binding != binding or capture_input(current, current_binding, db) != data:
                raise ReviewInputError("Az eredeti bemenet ellenőrzés közben megváltozott.")
            record.proposal = proposal
            record.outcome = "COMPLETED_DRAFT"
    except ReviewReferenceError as exc:
        record.outcome, record.error = "FAILED_REFERENCE", str(exc)
    except ReviewInputError as exc:
        record.outcome, record.error = "BLOCKED_ANALYZER_INPUT", str(exc)
    except ReviewRuntimeError as exc:
        record.outcome, record.error = "BLOCKED_LOCAL_PREREQUISITE", str(exc)
    except OpenAIBlocked as exc:
        record.outcome = ("FAILED_" if record.calls["provider"] else "BLOCKED_") + "OPENAI_" + exc.code
        record.error = str(exc)
    except AIProviderError as exc:
        record.outcome, record.error = "FAILED_" + exc.error_code, exc.user_message
    except (ValidationError, PydanticSerializationError, AttributeError, TypeError, ValueError) as exc:
        record.outcome, record.error = "FAILED_SCHEMA", str(exc)
    except Exception:
        db.rollback()
        record.outcome, record.error = (
            "FAILED_REVIEW",
            "Az ellenőrzés nem fejeződött be; az eredeti elemzés külön elérhető.",
        )
    if permit is not None:
        record.request_metadata.update(
            single_use_consumed=permit.consumed,
            runtime_check=permit.runtime_check.model_dump(mode="json") if permit.runtime_check else None,
        )
    for name, key in (
        ("prepared-request.json", "request_sha256"),
        ("sent-request.json", "sent_request_sha256"),
        ("raw-response.json", "raw_response_sha256"),
        ("model-proposal.json", "model_proposal_sha256"),
    ):
        if (folder / name).exists():
            record.request_metadata[key] = digest((folder / name).read_bytes())
    if mode == "openai":
        capture_response_metadata(folder, record.request_metadata)
        diagnostic = folder / "error-diagnostics.json"
        if diagnostic.exists():
            record.request_metadata["error_diagnostics_sha256"] = digest(diagnostic.read_bytes())
    if mode == "ollama" and (folder / "raw-response.json").exists():
        try:
            envelope = json.loads((folder / "raw-response.json").read_bytes())
            if isinstance(envelope, dict):
                record.request_metadata["ollama_metrics"] = {
                    k: envelope.get(k)
                    for k in (
                        "done",
                        "done_reason",
                        "total_duration",
                        "load_duration",
                        "prompt_eval_duration",
                        "eval_duration",
                        "prompt_eval_count",
                        "eval_count",
                    )
                }
        except (ValueError, UnicodeDecodeError):
            record.request_metadata["raw_response_parse_error"] = True
    record.completed_at, record.duration_ms = utc_now(), int((time.monotonic() - started) * 1000)
    save(folder / "result.json", record.model_dump(mode="json"))
    record_audit_event(
        db,
        event_type="case_evidence_ai_review_completed",
        status=record.outcome,
        context={
            "case_package_id": package_id,
            "session_id": session_id,
            "review_id": record.review_id,
            "review_input_sha256": record.review_input_sha256,
            "provider": mode,
        },
    )
    db.commit()
    return record


def read_review(package_id, session_id, review_id):
    original, binding = bound_result(package_id, session_id)
    path = storage(session_id) / str(UUID(review_id)) / "result.json"
    if not path.exists():
        raise HTTPException(404, detail="Nincs ilyen lezárt MI-ellenőrzés; nem indítottunk új futást.")
    try:
        record = CaseAIReviewRecord.model_validate_json(path.read_bytes())
        if record.review_id != review_id or record.binding != binding:
            raise ValueError("Review belongs to a different analyzer result")
        if record.mode == "openai":
            if (record.outcome == "COMPLETED_DRAFT") != (record.proposal is not None):
                raise ValueError("Saved cloud outcome and proposal differ")
            if record.proposal is not None and json.loads((path.parent / "model-proposal.json").read_bytes()) != (
                record.proposal.model_dump(mode="json")
            ):
                raise ValueError("Saved cloud proposal differs from the accepted provider output")
        for name, key in (
            ("sent-request.json", "sent_request_sha256"),
            ("raw-response.json", "raw_response_sha256"),
            ("model-proposal.json", "model_proposal_sha256"),
            ("error-diagnostics.json", "error_diagnostics_sha256"),
        ):
            if (
                key in record.request_metadata
                and digest((path.parent / name).read_bytes()) != record.request_metadata[key]
            ):
                raise ValueError("Saved request or raw output differs")
        if record.proposal or (
            record.mode == "openai"
            and (record.review_input_sha256 is not None or "sent_request_sha256" in record.request_metadata)
        ):
            data = capture_input(
                original, binding, prompt_version=record.request_metadata.get("prompt_version", LEGACY_PROMPT_VERSION)
            )
            if data["review_input_sha256"] != record.review_input_sha256 or record.sources != {
                s.source_id: s for s in original.package.sources
            }:
                raise ValueError("Saved review input differs")
            if json.loads((path.parent / "input.json").read_bytes()) != data:
                raise ValueError("Saved actual input differs")
            if record.mode == "openai" and record.analyzer_request_sha256 != data["analyzer_request_sha256"]:
                raise ValueError("Saved analyzer request identity differs")
            if (record.proposal or "request_sha256" in record.request_metadata) and digest(
                (path.parent / "prepared-request.json").read_bytes()
            ) != record.request_metadata.get("request_sha256"):
                raise ValueError("Saved actual request differs")
        if record.proposal:
            validate_proposal(record.proposal, original, record.review_input_sha256)
            if record.mode == "ollama":
                wire = (path.parent / "prepared-request.json").read_bytes()
                check = RuntimeTokenCheck.model_validate(record.request_metadata["runtime_check"])
                authorization = json.loads((path.parent / "authorization.json").read_bytes())
                if (
                    check.decision(wire, check.identity) != "CONTEXT_FITS_GENERATION_DISABLED"
                    or (path.parent / "sent-request.json").read_bytes() != wire
                    or (path.parent / "authorization.consumed").read_text() != digest(wire)
                    or authorization["request_sha256"] != digest(wire)
                    or authorization["prompt_version"] != record.request_metadata["prompt_version"]
                    or authorization["runtime_check"] != check.model_dump(mode="json")
                    or not record.request_metadata["single_use_consumed"]
                ):
                    raise ValueError("Saved live verification or authorization differs")
        if record.mode == "openai" and "sent_request_sha256" in record.request_metadata:
            # Reopen from the pinned analyzer, never from current package membership or a new search.
            data = capture_input(original, binding, prompt_version=record.request_metadata["prompt_version"])
            grant = json.loads((path.parent / "authorization.json").read_bytes())
            grant_sha = grant.pop("authorization_sha256")
            profile = OpenAIProfile.model_validate(record.request_metadata["profile"])
            wire = (path.parent / "prepared-request.json").read_bytes()
            if (
                digest(canonical_json(grant)) != grant_sha
                or grant_sha != record.request_metadata["authorization_sha256"]
                or (path.parent / "authorization.consumed").read_text() != grant_sha
                or grant["request_id"] != record.review_id
                or grant["request_sha256"] != digest(wire)
                or digest(wire) != record.request_metadata["request_sha256"]
                or (path.parent / "sent-request.json").read_bytes() != wire
                or grant["model"] != profile.model
                or grant["profile_sha256"] != profile.fingerprint()
                or grant["profile_sha256"] != record.request_metadata["profile_sha256"]
                or grant["prompt_version"] != record.request_metadata["prompt_version"]
                or grant["data_scope"] != review_data_scope(binding, data)
                or grant["data_scope"] != record.request_metadata["data_scope"]
                or not record.request_metadata["single_use_consumed"]
            ):
                raise ValueError("Saved cloud review authorization differs")
    except (ValidationError, ValueError, OSError, KeyError) as exc:
        raise HTTPException(409, detail="A mentett MI-ellenőrzés vagy eredete eltér.") from exc
    return record


def review_context(package_id, session_id):
    original, binding = bound_result(package_id, session_id)
    records = [
        read_review(package_id, session_id, path.parent.name) for path in storage(session_id).glob("*/result.json")
    ]
    records.sort(key=lambda r: (r.recorded_at, r.review_id), reverse=True)
    return CaseAIReviewContext(original=original, binding=binding, records=records)
