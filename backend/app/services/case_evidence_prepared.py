"""Explicit CLI-only replay of frozen case input; no search or browser snapshot creation."""

import hashlib
import json
import os
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.ai.base import AIProviderError
from app.core.config import get_settings
from app.models.document import utc_now
from app.prompts.case_evidence_analysis import PROMPT_VERSION, SYSTEM_INSTRUCTION, build_user_prompt
from app.schemas.case_evidence import CaseEvidenceResult
from app.schemas.case_package_search import CaseSearchResult
from app.services.case_evidence_analysis import accept_case_proposal
from app.services.case_evidence_package import CaseEvidenceTransfer, build_case_evidence_package
from app.services.evidence_local import save
from app.services.evidence_openai import (
    BudgetContinuation,
    OpenAIBlocked,
    OpenAIProfile,
    authorize_openai_call,
    capture_response_metadata,
    estimate,
    inspect_continuation_budget,
)
from app.services.evidence_package import canonical_json

SHA = r"^[0-9a-f]{64}$"
FILES = {
    "prepared-request.json",
    "profile.json",
    "package.json",
    "search.result.json",
    "source-snapshot.json",
    "database.sqlite3",
    "system.txt",
    "user.txt",
    "input.pending.json",
    "EVALUATION.pending.json",
}


class FrozenManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal["frozen_case_openai_v1", "frozen_case_openai_continuation_v1"]
    request_sha256: str = Field(pattern=SHA)
    profile_sha256: str = Field(pattern=SHA)
    package_sha256: str = Field(pattern=SHA)
    scope_sha256: str = Field(pattern=SHA)
    files: dict[str, str]
    code_files: dict[str, str] = Field(min_length=1)
    continuation: BudgetContinuation | None = None

    @model_validator(mode="after")
    def continuation_version(self):
        if (self.version == "frozen_case_openai_continuation_v1") != (self.continuation is not None):
            raise ValueError("Continuation requires its own manifest version")
        return self


class ProcessingAttestation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal["manual_openai_processing_v1"]
    request_sha256: str = Field(pattern=SHA)
    profile_sha256: str = Field(pattern=SHA)
    endpoint: Literal["https://api.openai.com/v1/chat/completions"]
    project_reference: str | None = None
    project_geography: Literal["UNKNOWN", "GLOBAL", "REGIONAL"] = "UNKNOWN"
    regional_surcharge_percent: Decimal | None = None
    checked_at: AwareDatetime | None = None
    confirmed_global_standard: bool = Field(default=False, strict=True)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def local_file(root, name):
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise OpenAIBlocked("FROZEN_FILE_INVALID")
    return path


@contextmanager
def source_session(bundle):
    path = local_file(bundle, "database.sqlite3")
    engine = create_engine("sqlite:///file:" + quote(str(path), safe="/") + "?mode=ro&uri=true")
    try:
        with Session(engine) as db:
            yield db
    finally:
        engine.dispose()


@dataclass(frozen=True)
class PreparedCase:
    payload: bytes
    profile: OpenAIProfile
    transfer: CaseEvidenceTransfer
    search: CaseSearchResult
    check: dict
    continuation: BudgetContinuation | None = None

    def summary(self):
        return {
            "status": "DRY_RUN_OK_NOT_AUTHORIZED",
            "request_sha256": digest(self.payload),
            "profile_sha256": self.profile.fingerprint(),
            "package_sha256": self.transfer.sha256,
            "scope_sha256": self.search.scope_sha256,
            "estimate": self.check,
            "searches": 0,
            "generations": 0,
            "authorizations": 0,
            "reservations": 0,
            "processing_attestation_verified": False,
        }


def check_frozen_case(bundle: Path, *, request_sha256: str, profile_sha256: str, manifest_sha256: str, code_root: Path):
    raw = local_file(bundle, "MANIFEST.json").read_bytes()
    if digest(raw) != manifest_sha256:
        raise OpenAIBlocked("FROZEN_MANIFEST_HASH_MISMATCH")
    manifest = FrozenManifest.model_validate_json(raw)
    if manifest.request_sha256 != request_sha256 or manifest.profile_sha256 != profile_sha256:
        raise OpenAIBlocked("FROZEN_APPROVAL_HASH_MISMATCH")
    if set(manifest.files) != FILES:
        raise OpenAIBlocked("FROZEN_FILE_LIST_MISMATCH")
    for root, paths in ((bundle, manifest.files), (code_root, manifest.code_files)):
        for name, expected in paths.items():
            if digest(local_file(root, name).read_bytes()) != expected:
                raise OpenAIBlocked("FROZEN_FILE_HASH_MISMATCH")
    payload = local_file(bundle, "prepared-request.json").read_bytes()
    profile = OpenAIProfile.model_validate_json(local_file(bundle, "profile.json").read_bytes())
    if digest(payload) != request_sha256 or profile.fingerprint() != profile_sha256:
        raise OpenAIBlocked("FROZEN_REQUEST_OR_PROFILE_MISMATCH")
    if profile.service_tier != "default":
        raise OpenAIBlocked("EXPLICIT_STANDARD_TIER_REQUIRED")
    search = CaseSearchResult.model_validate_json(local_file(bundle, "search.result.json").read_bytes())
    inputs = json.loads(local_file(bundle, "input.pending.json").read_bytes())
    if search.id != inputs["request_id"] or search.case_package_id != inputs["case_package_id"]:
        raise OpenAIBlocked("FROZEN_SEARCH_IDENTITY_MISMATCH")
    with source_session(bundle) as db:
        transfer = build_case_evidence_package(
            db, package_id=search.case_package_id, search_id=search.id, max_bytes=20000
        )
    if (
        transfer.payload != local_file(bundle, "package.json").read_bytes()
        or transfer.sha256 != manifest.package_sha256
        or transfer.package.search.scope_sha256 != manifest.scope_sha256
        or transfer.package.search.response_sha256 != digest(canonical_json(search.model_dump(mode="json")))
    ):
        raise OpenAIBlocked("FROZEN_SOURCE_SCOPE_MISMATCH")
    if not search.hits or not transfer.package.selected_hits:
        raise OpenAIBlocked("FROZEN_NO_SOURCES")
    user = build_user_prompt(transfer, question=inputs["question"])
    if (
        local_file(bundle, "system.txt").read_bytes() != SYSTEM_INSTRUCTION.encode()
        or local_file(bundle, "user.txt").read_bytes() != user.encode()
        or profile.provider().prepare_structured_request(
            system_instruction=SYSTEM_INSTRUCTION, user_input=user, prompt_version=PROMPT_VERSION
        )
        != payload
    ):
        raise OpenAIBlocked("FROZEN_ADAPTER_REQUEST_MISMATCH")
    if manifest.continuation is not None:
        manifest.continuation.check_profile(profile)
    return PreparedCase(payload, profile, transfer, search, estimate(payload, profile), manifest.continuation)


def check_processing(raw, prepared):
    attestation = ProcessingAttestation.model_validate_json(raw)
    if (
        attestation.request_sha256 != digest(prepared.payload)
        or attestation.profile_sha256 != prepared.profile.fingerprint()
        or not attestation.confirmed_global_standard
        or not attestation.project_reference
        or not attestation.project_reference.strip()
        or attestation.checked_at is None
        or not 0 <= (datetime.now(timezone.utc) - attestation.checked_at).total_seconds() <= 86400
    ):
        raise OpenAIBlocked("PROCESSING_ATTESTATION_REQUIRED_OR_STALE")
    if attestation.project_geography != "GLOBAL" or attestation.regional_surcharge_percent != Decimal(0):
        raise OpenAIBlocked("REGIONAL_PROFILE_REVIEW_REQUIRED")
    return attestation


@contextmanager
def execution_config(bundle, root):
    names = {
        "EVIDENCE_OPENAI_CONFIG": str(local_file(bundle, "profile.json")),
        "UPLOAD_STORAGE_DIR": str(root / "uploads"),
    }
    before = {k: os.environ.get(k) for k in names}
    os.environ.update(names)
    get_settings.cache_clear()
    try:
        yield
    finally:
        for key, value in before.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        get_settings.cache_clear()


def execution_state_root(code_root):
    return code_root / "tmp" / "openai-once-execution-state"


def check_frozen_continuation(prepared, code_root):
    continuation = prepared.continuation
    if continuation is None:
        return None
    root = execution_state_root(code_root)
    if (root / "continuation-attempts" / str(continuation.attempt_id)).exists() or (
        root / "uploads/case-evidence-sessions" / str(continuation.attempt_id)
    ).exists():
        raise OpenAIBlocked("EXECUTION_ALREADY_ATTEMPTED")
    previous = root / "uploads/case-evidence-sessions" / str(continuation.prior_request_id)
    try:
        result_raw = (previous / "result.json").read_bytes()
        result = CaseEvidenceResult.model_validate_json(result_raw)
        grant = json.loads((previous / "authorization.json").read_bytes())
        if (
            digest(result_raw) != continuation.prior_result_sha256
            or result.request_metadata.get("sha256") != digest(prepared.payload)
            or result.request_metadata.get("profile_sha256") != continuation.prior_profile.fingerprint()
            or result.request_id != str(continuation.prior_request_id)
            or grant["request_id"] != result.request_id
            or grant["request_sha256"] != digest(prepared.payload)
            or grant["profile_sha256"] != continuation.prior_profile.fingerprint()
            or result.request_metadata.get("authorization_sha256") != grant["authorization_sha256"]
            or digest(canonical_json({k: v for k, v in grant.items() if k != "authorization_sha256"}))
            != grant["authorization_sha256"]
            or (previous / "authorization.consumed").read_text() != grant["authorization_sha256"]
            or not (root / "attempts" / prepared.profile.budget_id).is_dir()
        ):
            raise OpenAIBlocked("CONTINUATION_PREDECESSOR_CHANGED")
    except (ValueError, OSError, KeyError):
        raise OpenAIBlocked("CONTINUATION_PREDECESSOR_CHANGED") from None
    summary = inspect_continuation_budget(
        prepared.profile, continuation, root / "uploads/openai-budgets" / (prepared.profile.budget_id + ".jsonl")
    )
    if (
        summary["prior_request_sha256"] != digest(prepared.payload)
        or summary["prior_authorization_sha256"] != grant["authorization_sha256"]
    ):
        raise OpenAIBlocked("CONTINUATION_PREDECESSOR_CHANGED")
    return summary


def execute_frozen_case(bundle, *, approved: bool, processing_path: Path, code_root: Path, transport=None, **hashes):
    """CLI-only. The explicit operator command is the one-call approval, never a dry-run side effect."""
    if not approved:
        raise OpenAIBlocked("EXPLICIT_ONE_CALL_APPROVAL_REQUIRED")
    prepared = check_frozen_case(bundle, code_root=code_root, **hashes)
    check_frozen_continuation(prepared, code_root)
    processing_raw = processing_path.read_bytes()
    check_processing(processing_raw, prepared)
    root = execution_state_root(code_root)
    with execution_config(bundle, root):
        if prepared.profile.purpose == "live" and not get_settings().openai_api_key:
            raise OpenAIBlocked("MISSING_API_KEY")
        continuation = prepared.continuation
        attempt_id = str(continuation.attempt_id) if continuation else prepared.search.id
        attempts = root / ("continuation-attempts" if continuation else "attempts")
        attempts.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            (attempts / (attempt_id if continuation else prepared.profile.budget_id)).mkdir(mode=0o700)
        except FileExistsError:
            raise OpenAIBlocked("EXECUTION_ALREADY_ATTEMPTED") from None
        folder = root / "uploads" / "case-evidence-sessions" / attempt_id
        folder.mkdir(parents=True, mode=0o700)
        inputs = json.loads(local_file(bundle, "input.pending.json").read_bytes())
        save(folder / "input.json", inputs)
        save(folder / "processing-attestation.json", json.loads(processing_raw))
        save(
            folder / "operator-approval.json",
            {
                "origin": "EXPLICIT_LOCAL_CLI_OPERATOR_COMMAND_NOT_AUTHENTICATED",
                "recorded_at": utc_now().isoformat(),
                "request_sha256": digest(prepared.payload),
                "profile_sha256": prepared.profile.fingerprint(),
                "processing_sha256": digest(processing_raw),
                "max_generations": 1,
                "retry": 0,
                "fallback": 0,
            },
        )
        result = CaseEvidenceResult(
            request_id=attempt_id,
            case_package_id=prepared.search.case_package_id,
            question=inputs["question"],
            search_query=prepared.search.query,
            search_mode=prepared.search.search_mode,
            mode="openai",
            created_at=utc_now(),
            outcome="RUNNING",
            search=prepared.search,
            package=prepared.transfer.package,
            package_sha256=prepared.transfer.sha256,
            calls={"search": 0, "provider": 0, "generation": 0, "retry": 0, "fallback": 0},
            request_metadata={
                "prompt_version": PROMPT_VERSION,
                "sha256": digest(prepared.payload),
                "model": prepared.profile.model,
                "provider": "openai",
                "frozen_manifest_sha256": hashes["manifest_sha256"],
                **(
                    {
                        "source_search_request_id": prepared.search.id,
                        "budget_continuation": continuation.model_dump(mode="json"),
                    }
                    if continuation
                    else {}
                ),
            },
        )
        (folder / "package.json").write_bytes(prepared.transfer.payload)
        started = time.monotonic()

        def verify_scope():
            check_frozen_case(bundle, code_root=code_root, **hashes)
            if processing_path.read_bytes() != processing_raw:
                raise OpenAIBlocked("PROCESSING_ATTESTATION_CHANGED")
            check_processing(processing_raw, prepared)

        try:
            user = json.loads(prepared.payload)["messages"][1]["content"]
            scope = {
                "case_package_id": prepared.search.case_package_id,
                "scope_sha256": prepared.search.scope_sha256,
                "package_sha256": prepared.transfer.sha256,
                "members": [m.model_dump(mode="json") for m in prepared.search.members],
                "source_ids": [s.source_id for s in prepared.transfer.package.sources],
                "processing_sha256": digest(processing_raw),
            }
            provider, wire, metadata = authorize_openai_call(
                user=user,
                system=SYSTEM_INSTRUCTION,
                prompt_version=PROMPT_VERSION,
                scope=scope,
                folder=folder,
                calls=result.calls,
                transport=transport,
                verify_scope=verify_scope,
                profile=prepared.profile,
                prepared_payload=prepared.payload,
                budget_continuation=continuation,
            )
            result.request_metadata.update(metadata)
            result.calls["provider"] = 1
            response = provider.send_prepared(wire, prompt_version=PROMPT_VERSION)
            capture_response_metadata(folder, result.request_metadata)
            if result.request_metadata.get("returned_model") not in prepared.profile.allowed_response_models:
                result.outcome = "FAILED_RETURNED_MODEL_MISMATCH"
            elif result.request_metadata.get("provider_limit_violation"):
                result.outcome = "FAILED_PROVIDER_LIMIT"
            elif result.request_metadata.get("returned_service_tier") != "default":
                result.outcome = "FAILED_RETURNED_SERVICE_TIER_MISMATCH"
            else:
                proposal = response.output.model_dump(warnings="error")
                save(folder / "model-proposal.json", proposal)
                with source_session(bundle) as db:
                    result.outcome = accept_case_proposal(
                        db, result=result, transfer=prepared.transfer, proposal=proposal
                    )
        except OpenAIBlocked as exc:
            result.outcome, result.error = "BLOCKED_OPENAI_" + exc.code, str(exc)
        except AIProviderError as exc:
            result.outcome, result.error = "FAILED_" + exc.error_code, exc.user_message
        except Exception as exc:
            result.outcome, result.error = "FAILED_FROZEN_EXECUTION", type(exc).__name__
        finally:
            capture_response_metadata(folder, result.request_metadata)
            result.duration_ms = int((time.monotonic() - started) * 1000)
            if not result.outcome.startswith("SUCCEEDED"):
                result.claims = []
            save(folder / "result.json", result.model_dump(mode="json"))
        return result
