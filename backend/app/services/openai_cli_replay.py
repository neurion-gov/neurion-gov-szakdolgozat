"""Read-only, explicitly pinned CLI archives; never authorizes, reserves or generates."""

import json
import os
import shutil
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.ai.base import AIProviderError
from app.ai.openai_provider import OpenAIProvider
from app.models.document import Document
from app.prompts.case_evidence_analysis import PROMPT_VERSION, SYSTEM_INSTRUCTION, build_user_prompt
from app.schemas.case_evidence import CaseEvidenceRequest, CaseEvidenceResult
from app.schemas.case_package_search import CaseSearchResult
from app.services.case_evidence_analysis import accept_case_proposal
from app.services.case_evidence_package import build_case_evidence_package
from app.services.case_evidence_prepared import (
    FILES,
    FrozenManifest,
    ProcessingAttestation,
    digest,
    local_file,
    source_session,
)
from app.services.evidence_openai import OpenAIProfile
from app.services.evidence_package import canonical_json

SHA = r"^[0-9a-f]{64}$"
RUN_FILES = {
    "result.json",
    "input.json",
    "prepared-request.json",
    "sent-request.json",
    "raw-response.json",
    "model-proposal.json",
    "package.json",
    "authorization.json",
    "authorization.consumed",
    "processing-attestation.json",
    "operator-approval.json",
    "context-cost-estimate.json",
}
PREVIOUS_FILES = {
    "result.json",
    "authorization.json",
    "authorization.consumed",
    "prepared-request.json",
    "sent-request.json",
}


class ArchiveManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(pattern="^openai_cli_replay_archive_v1$")
    attempt_id: UUID
    frozen_manifest_sha256: str = Field(pattern=SHA)
    result_sha256: str = Field(pattern=SHA)
    files: dict[str, str]


class ReplayCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(pattern="^openai_cli_replay_catalog_v1$")
    entries: dict[UUID, str]


class CLIReplay(BaseModel):
    format_version: str = "openai_cli_replay_v1"
    read_only: bool = True
    origin: str = "SAVED_OPENAI_CLI_CONTINUATION"
    replay_id: UUID
    source_search_id: str
    frozen_manifest_sha256: str
    result_sha256: str
    request_sha256: str
    result: CaseEvidenceResult


def require(condition):
    if not condition:
        raise ValueError("CLI_ARCHIVE_BINDING_MISMATCH")


def read_json(folder, name):
    return json.loads(local_file(folder, name).read_bytes())


def check_grant(folder, result, profile):
    grant = read_json(folder, "authorization.json")
    signature = grant.pop("authorization_sha256")
    require(digest(canonical_json(grant)) == signature == result.request_metadata["authorization_sha256"])
    require(local_file(folder, "authorization.consumed").read_text() == signature)
    require(grant["request_id"] == result.request_id)
    require(grant["request_sha256"] == result.request_metadata["sha256"])
    require(grant["profile_sha256"] == profile.fingerprint() == result.request_metadata["profile_sha256"])
    require(grant["model"] == profile.model and grant["prompt_version"] == PROMPT_VERSION)
    require(grant["data_scope"] == result.request_metadata["data_scope"])
    return grant


def validate_archive(folder: Path, expected_hash: str) -> CLIReplay:
    """Validate original bytes and the explicit continuation, not a forged HTTP session."""
    raw_manifest = local_file(folder, "ARCHIVE.json").read_bytes()
    require(digest(raw_manifest) == expected_hash)
    pin = ArchiveManifest.model_validate_json(raw_manifest)
    require(str(pin.attempt_id) == folder.name)
    allowed = {"bundle/" + name for name in FILES | {"MANIFEST.json"}}
    allowed |= {"run/" + name for name in RUN_FILES} | {"previous/" + name for name in PREVIOUS_FILES}
    allowed.add("processing.original.json")
    require(set(pin.files) == allowed)
    for name, expected in pin.files.items():
        require(digest(local_file(folder, name).read_bytes()) == expected)
    bundle, run, previous = folder / "bundle", folder / "run", folder / "previous"
    require(digest(local_file(bundle, "MANIFEST.json").read_bytes()) == pin.frozen_manifest_sha256)
    manifest = FrozenManifest.model_validate_json(local_file(bundle, "MANIFEST.json").read_bytes())
    require(set(manifest.files) == FILES and manifest.continuation is not None)
    for name, expected in manifest.files.items():
        require(digest(local_file(bundle, name).read_bytes()) == expected)
    result_bytes = local_file(run, "result.json").read_bytes()
    require(digest(result_bytes) == pin.result_sha256)
    result = CaseEvidenceResult.model_validate_json(result_bytes)
    continuation = manifest.continuation
    require(str(pin.attempt_id) == result.request_id == str(continuation.attempt_id))
    require(result.mode == "openai" and result.outcome.startswith("SUCCEEDED"))
    require(result.request_metadata["frozen_manifest_sha256"] == pin.frozen_manifest_sha256)
    require(result.request_metadata["budget_continuation"] == continuation.model_dump(mode="json"))
    profile = OpenAIProfile.model_validate_json(local_file(bundle, "profile.json").read_bytes())
    continuation.check_profile(profile)
    require(profile.model_dump(mode="json") == result.request_metadata["profile"])
    require(profile.fingerprint() == manifest.profile_sha256)
    search = CaseSearchResult.model_validate_json(local_file(bundle, "search.result.json").read_bytes())
    inputs = read_json(bundle, "input.pending.json")
    request = CaseEvidenceRequest.model_validate({k: v for k, v in inputs.items() if k != "case_package_id"})
    require(inputs == read_json(run, "input.json"))
    require(result.search == search and search.id == inputs["request_id"] == str(continuation.prior_request_id))
    require(result.request_metadata["source_search_request_id"] == search.id)
    require(result.case_package_id == search.case_package_id == inputs["case_package_id"])
    require(result.question == inputs["question"] and result.search_query == search.query == inputs["search_query"])
    require(result.search_mode == search.search_mode == request.search_mode)
    wire = local_file(bundle, "prepared-request.json").read_bytes()
    require(
        wire
        == local_file(run, "prepared-request.json").read_bytes()
        == local_file(run, "sent-request.json").read_bytes()
    )
    require(
        digest(wire)
        == manifest.request_sha256
        == result.request_metadata["sha256"]
        == result.request_metadata["sent_request_sha256"]
    )
    require(result.request_metadata["single_use_consumed"] is True)
    processing_raw = local_file(folder, "processing.original.json").read_bytes()
    processing = ProcessingAttestation.model_validate_json(processing_raw)
    require(json.loads(processing_raw) == read_json(run, "processing-attestation.json"))
    require(processing.request_sha256 == manifest.request_sha256 and processing.profile_sha256 == profile.fingerprint())
    require(
        processing.confirmed_global_standard
        and processing.project_geography == "GLOBAL"
        and processing.regional_surcharge_percent == 0
    )
    operator = read_json(run, "operator-approval.json")
    require(
        operator["request_sha256"] == manifest.request_sha256 and operator["profile_sha256"] == profile.fingerprint()
    )
    require(operator["processing_sha256"] == digest(processing_raw) and operator["max_generations"] == 1)
    grant = check_grant(run, result, profile)
    require(grant["budget_continuation_sha256"] == digest(canonical_json(continuation.model_dump(mode="json"))))
    require(
        grant["data_scope"]
        == {
            "case_package_id": result.case_package_id,
            "scope_sha256": search.scope_sha256,
            "package_sha256": result.package_sha256,
            "members": [m.model_dump(mode="json") for m in search.members],
            "source_ids": [s.source_id for s in result.package.sources],
            "processing_sha256": digest(processing_raw),
        }
    )
    old_bytes = local_file(previous, "result.json").read_bytes()
    require(digest(old_bytes) == continuation.prior_result_sha256)
    old = CaseEvidenceResult.model_validate_json(old_bytes)
    require(old.request_id == str(continuation.prior_request_id) and old.case_package_id == result.case_package_id)
    require(old.question == result.question and old.search == search and old.package == result.package)
    require(old.request_metadata["profile"] == continuation.prior_profile.model_dump(mode="json"))
    check_grant(previous, old, continuation.prior_profile)
    require(
        local_file(previous, "prepared-request.json").read_bytes()
        == local_file(previous, "sent-request.json").read_bytes()
        == wire
    )
    raw = local_file(run, "raw-response.json").read_bytes()
    require(digest(raw) == result.request_metadata["raw_response_sha256"])
    parsed = OpenAIProvider.parse_structured_response(raw, prompt_version=PROMPT_VERSION, require_metadata=True)
    proposal = read_json(run, "model-proposal.json")
    require(parsed.output.model_dump(mode="json") == proposal)
    envelope = json.loads(raw)
    require(envelope["model"] in profile.allowed_response_models and envelope["service_tier"] == "default")
    require(
        envelope["id"] == result.request_metadata["response_id"]
        and envelope["model"] == result.request_metadata["returned_model"]
    )
    require(
        result.request_metadata["finish_reason"] == "stop" and result.request_metadata["usage"] == envelope["usage"]
    )
    database = local_file(bundle, "database.sqlite3")
    # A WAL snapshot can create sidecars even with mode=ro; accept standalone snapshots only.
    with database.open("rb") as snapshot:
        require(snapshot.read(20)[18:20] == b"\x01\x01")
    require(
        not any(p.exists() or p.is_symlink() for p in (Path(str(database) + s) for s in ("-wal", "-shm", "-journal")))
    )
    with source_session(bundle) as db:
        require(all(d.source_type == "synthetic_development" for d in db.scalars(select(Document))))
        transfer = build_case_evidence_package(
            db, package_id=result.case_package_id, search_id=search.id, max_bytes=20000
        )
        require(
            transfer.payload
            == local_file(bundle, "package.json").read_bytes()
            == local_file(run, "package.json").read_bytes()
        )
        require(
            transfer.sha256 == result.package_sha256 == manifest.package_sha256 and transfer.package == result.package
        )
        require(search.scope_sha256 == manifest.scope_sha256)
        user = build_user_prompt(transfer, question=result.question)
        require(local_file(bundle, "system.txt").read_text() == SYSTEM_INSTRUCTION)
        require(local_file(bundle, "user.txt").read_text() == user)
        require(
            profile.provider().prepare_structured_request(
                system_instruction=SYSTEM_INSTRUCTION, user_input=user, prompt_version=PROMPT_VERSION
            )
            == wire
        )
        reconstructed = result.model_copy(deep=True)
        reconstructed.claims = []
        require(accept_case_proposal(db, result=reconstructed, transfer=transfer, proposal=proposal) == result.outcome)
        require(reconstructed.claims == result.claims)
    require(digest(local_file(folder, "ARCHIVE.json").read_bytes()) == expected_hash)
    require(all(digest(local_file(folder, name).read_bytes()) == expected for name, expected in pin.files.items()))
    return CLIReplay(
        replay_id=pin.attempt_id,
        source_search_id=search.id,
        frozen_manifest_sha256=pin.frozen_manifest_sha256,
        result_sha256=pin.result_sha256,
        request_sha256=digest(wire),
        result=result,
    )


def catalog():
    name, expected = os.getenv("OPENAI_CLI_REPLAY_CATALOG"), os.getenv("OPENAI_CLI_REPLAY_CATALOG_SHA256")
    if not name and not expected:
        return None, ReplayCatalog(version="openai_cli_replay_catalog_v1", entries={})
    if not name or not expected:
        raise ValueError("CLI_REPLAY_CATALOG_NOT_PINNED")
    path = Path(name).resolve(strict=True)
    raw = path.read_bytes()
    require(digest(raw) == expected)
    return path.parent, ReplayCatalog.model_validate_json(raw)


def read_replay(replay_id: UUID) -> CLIReplay:
    try:
        root, index = catalog()
        if replay_id not in index.entries:
            raise HTTPException(404, detail="Nincs ilyen importált CLI-próba.")
        folder = local_file(root, str(replay_id) + "/ARCHIVE.json").parent
        return validate_archive(folder, index.entries[replay_id])
    except (ValueError, KeyError, TypeError, AttributeError, OSError, SQLAlchemyError, AIProviderError) as exc:
        raise HTTPException(
            409, detail="A CLI-bizonyíték hiányos vagy eltér; nincs helyettesítés vagy új küldés."
        ) from exc


def list_replays():
    try:
        _, index = catalog()
        return [
            {
                "replay_id": str(key),
                "question": item.result.question,
                "created_at": item.result.created_at,
                "outcome": item.result.outcome,
            }
            for key in index.entries
            for item in [read_replay(key)]
        ]
    except (ValueError, OSError) as exc:
        raise HTTPException(409, detail="A CLI-katalógus nincs érvényesen rögzítve.") from exc


def import_archive(*, bundle, run, previous, processing, destination, manifest_sha256, result_sha256):
    """Explicit offline copy into a new synthetic-only store; no original file is changed."""
    bundle, run, previous, destination = (Path(p).resolve() for p in (bundle, run, previous, destination))
    require(digest(local_file(bundle, "MANIFEST.json").read_bytes()) == manifest_sha256)
    result_raw = local_file(run, "result.json").read_bytes()
    require(digest(result_raw) == result_sha256)
    processing = Path(processing).resolve(strict=True)
    result = CaseEvidenceResult.model_validate_json(result_raw)
    require(not any(destination.is_relative_to(p) or p.is_relative_to(destination) for p in (bundle, run, previous)))
    destination.mkdir(parents=True, exist_ok=False, mode=0o700)
    try:
        folder = destination / str(UUID(result.request_id))
        for source, prefix, names in (
            (bundle, "bundle", FILES | {"MANIFEST.json"}),
            (run, "run", RUN_FILES),
            (previous, "previous", PREVIOUS_FILES),
        ):
            (folder / prefix).mkdir(parents=True, mode=0o700)
            for name in names:
                shutil.copyfile(local_file(source, name), folder / prefix / name)
        shutil.copyfile(processing, folder / "processing.original.json")
        files = {str(p.relative_to(folder)): digest(p.read_bytes()) for p in folder.rglob("*") if p.is_file()}
        pin = ArchiveManifest(
            version="openai_cli_replay_archive_v1",
            attempt_id=result.request_id,
            frozen_manifest_sha256=manifest_sha256,
            result_sha256=result_sha256,
            files=files,
        )
        (folder / "ARCHIVE.json").write_bytes(canonical_json(pin.model_dump(mode="json")))
        pin_sha = digest((folder / "ARCHIVE.json").read_bytes())
        validate_archive(folder, pin_sha)
        raw = canonical_json(
            ReplayCatalog(
                version="openai_cli_replay_catalog_v1", entries={UUID(result.request_id): pin_sha}
            ).model_dump(mode="json")
        )
        (destination / "catalog.json").write_bytes(raw)
        return {
            "catalog": str(destination / "catalog.json"),
            "catalog_sha256": digest(raw),
            "replay_id": result.request_id,
        }
    except Exception:
        shutil.rmtree(destination)
        raise
