"""Explicit local-only exploratory runs, preserving the existing mock-only endpoint."""

import json
import time
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.ai.evidence_ollama_request import prepare_ollama_evidence_request
from app.ai.qwen35_runtime import run as verify_runtime
from app.core.config import get_settings
from app.db.session import get_db
from app.models.document import AnalysisRun
from app.prompts.evidence_analysis import build_user_prompt
from app.schemas.analysis import AnalysisRunResponse
from app.schemas.evidence_analysis import EvidenceSessionRequest as SessionRequest
from app.services.evidence_analysis import analyze_retrieved_evidence
from app.services.evidence_local import authorize_local_call, runtime_profile, save
from app.services.evidence_package import build_evidence_package
from app.services.source_retrieval import RetrievalError, scoped_version, search_segments

router = APIRouter(prefix="/api/documents", tags=["local-evidence-sessions"])


def local_access(request: Request):
    # Local deployment boundary, not user ACL. Reject cross-site POSTs as well.
    if request.client is None or request.client.host not in ("127.0.0.1", "::1"):
        raise HTTPException(403, detail="Csak helyi elérés engedélyezett; nincs felhasználói ACL.")
    host = request.headers.get("host", "").split(":")[0]
    origin = request.headers.get("origin")
    if host not in ("127.0.0.1", "localhost") or (origin and origin not in get_settings().cors_allowed_origins):
        raise HTTPException(403, detail="Nem engedélyezett helyi eredet.")


def storage() -> Path:
    root = get_settings().upload_storage_dir / "evidence-sessions"
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


def scoped(db, document_id, version_id):
    try:
        scoped_version(db, document_id=str(document_id), document_version_id=str(version_id))
    except RetrievalError as exc:
        raise HTTPException(exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc
    return {"document_id": str(document_id), "document_version_id": str(version_id)}


@router.post("/{document_id}/versions/{version_id}/evidence-sessions", dependencies=[Depends(local_access)])
def create_session(document_id: UUID, version_id: UUID, body: SessionRequest, db: Session = Depends(get_db)):
    scope = scoped(db, document_id, version_id)
    if body.mode == "ollama" and not body.confirm_live:
        raise HTTPException(422, detail="Az élő generálás kifejezett megerősítést igényel.")
    folder = storage() / str(body.request_id)
    submitted = {**body.model_dump(mode="json"), **scope, "label": "kézi, feltáró próba"}
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        raise HTTPException(409, detail="Ez az indításazonosító már felhasznált; nincs újrapróbálás.") from None
    save(folder / "input.json", submitted)
    start = time.monotonic()
    calls = {"search": 0, "generation": 0, "retry": 0, "fallback": 0}
    result = None
    try:
        calls["search"] += 1
        response = search_segments(db, **scope, query=body.search_query, search_mode=body.search_mode, limit=5)
        save(folder / "search.json", response.model_dump(mode="json"))
        kwargs = {"question": body.question}
        if body.mode == "ollama":
            config, profile = runtime_profile()
            kwargs["ollama_preflight"] = profile
            transfer = build_evidence_package(db, response, **scope, max_bytes=20000)
            (folder / "package.json").write_bytes(transfer.payload)
            prepared = prepare_ollama_evidence_request(
                user_input=build_user_prompt(transfer, question=body.question), profile=profile
            )
            if transfer.package.selected_hits and prepared.stop_code == "UNVERIFIED_PROVIDER_CONTEXT":
                payload = prepared.payload
                (folder / "prepared-request.json").write_bytes(payload)
                kwargs["ollama_once"] = authorize_local_call(
                    payload=payload,
                    profile=profile,
                    config=config,
                    folder=folder,
                    calls=calls,
                    prompt_version="source_evidence_analysis_v1",
                    authorization_id=str(body.request_id),
                    verify_runtime=verify_runtime,
                )
        execution = analyze_retrieved_evidence(db, response, **scope, **kwargs)
        run = db.get(AnalysisRun, execution.analysis_run_id)
        run.settings_snapshot = {
            **(run.settings_snapshot or {}),
            "interactive_question": body.question,
            "interactive_search_query": body.search_query,
            "interactive_request_id": str(body.request_id),
        }
        db.commit()
        result = {
            "mode": body.mode,
            "outcome": execution.outcome,
            "analysis": AnalysisRunResponse.model_validate(run).model_dump(mode="json"),
            "package": execution.transfer.package.model_dump(mode="json") if execution.transfer else None,
            "human_review_required": True,
            "semantic_support_verified": False,
            "calculation_eligible": False,
        }
    except Exception as exc:
        # Preserve errors without a retry or a fabricated successful empty answer.
        db.rollback()
        save(folder / "error.json", {"type": type(exc).__name__, "message": str(exc)})
        result = {
            "mode": body.mode,
            "outcome": "BLOCKED_LOCAL_PREREQUISITE",
            "analysis": None,
            "package": None,
            "error": str(exc),
            "human_review_required": True,
            "semantic_support_verified": False,
            "calculation_eligible": False,
        }
    finally:
        save(folder / "execution.json", {"calls": calls, "elapsed_seconds": time.monotonic() - start})
    result.update(
        request_id=str(body.request_id),
        question=body.question,
        search_query=body.search_query,
        search_mode=body.search_mode,
        **scope,
    )
    save(folder / "result.json", result)
    return result


@router.get("/{document_id}/versions/{version_id}/evidence-sessions", dependencies=[Depends(local_access)])
def list_sessions(document_id: UUID, version_id: UUID, db: Session = Depends(get_db)):
    scope = scoped(db, document_id, version_id)
    rows = []
    for path in sorted(storage().glob("*/result.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        row = json.loads(path.read_bytes())
        if all(row.get(k) == v for k, v in scope.items()):
            rows.append({k: row[k] for k in ("request_id", "question", "search_query", "outcome", "mode")})
    return rows


@router.get("/{document_id}/versions/{version_id}/evidence-sessions/{session_id}", dependencies=[Depends(local_access)])
def read_session(document_id: UUID, version_id: UUID, session_id: UUID, db: Session = Depends(get_db)):
    scope = scoped(db, document_id, version_id)
    path = storage() / str(session_id) / "result.json"
    if not path.exists():
        raise HTTPException(404, detail="Nincs lezárt eredmény; egy futó kérés nem indítható újra automatikusan.")
    result = json.loads(path.read_bytes())
    if any(result.get(k) != v for k, v in scope.items()):
        raise HTTPException(404, detail="Másik dokumentumverzió eredménye.")
    # Older blocked records have no package; recover only the originally stored input mode.
    if "search_mode" not in result:
        saved_input = json.loads((path.parent / "input.json").read_bytes())
        result = {**result, "search_mode": saved_input["search_mode"]}
    return result
