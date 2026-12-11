"""GET-only replay; intentionally separate from strict normal HTTP session history."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.api.evidence_sessions import local_access
from app.services.openai_cli_replay import CLIReplay, list_replays, read_replay

router = APIRouter(prefix="/api/openai-cli-replays", tags=["openai-cli-replay"], dependencies=[Depends(local_access)])


@router.get("")
def index():
    return list_replays()


@router.get("/{replay_id}", response_model=CLIReplay)
def read(replay_id: UUID):
    return read_replay(replay_id)


@router.get("/{replay_id}/claims/{claim_id}/sources/{source_id}")
def source(replay_id: UUID, claim_id: str, source_id: str):
    replay = read_replay(replay_id)
    claim = next((c for c in replay.result.claims if c.fact_id == claim_id), None)
    citation = next((s for s in claim.source_citations if s.source_id == source_id), None) if claim else None
    if citation is None:
        raise HTTPException(404, detail="Nem az állítás saját CLI-forrása.")
    return {
        "replay_id": replay.replay_id,
        "claim_id": claim_id,
        "result_sha256": replay.result_sha256,
        "package_sha256": replay.result.package_sha256,
        "source": citation,
        "status": "DRAFT",
        "semantic_support_verified": False,
        "read_only": True,
    }
