"""Shared append-only local session storage and exact-request authorization, never a global live switch."""

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

from app.ai.evidence_ollama_request import OllamaEvidencePreflight
from app.ai.ollama_context import RuntimeIdentity, RuntimeTokenCheck
from app.ai.ollama_once import SingleUseOllamaCall


def save(path: Path, data):
    # Publish only complete JSON; link is atomic and refuses to replace an existing record.
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
            os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def runtime_profile():
    path = os.environ.get("EVIDENCE_LOCAL_CONFIG")
    if not path:
        raise ValueError("Az élő helyi mód nincs konfigurálva.")
    config = json.loads(Path(path).read_bytes())
    profile = OllamaEvidencePreflight.model_validate(config["profile"])
    if (
        profile.model_name != "qwen3.5:35b"
        or profile.think is not False
        or profile.observed_model_digest != "72aac7c28be8ff9b81c2a270eb489c88e6d822a76ec0cb7bf34d965768848567"
        or (
            profile.temperature,
            profile.seed,
            profile.context_tokens,
            profile.reserved_output_tokens,
            profile.timeout_seconds,
        )
        != (0, 42, 32768, 6144, 180)
    ):
        raise ValueError("Nem az ellenőrzött 35b-profil van konfigurálva.")
    return config, profile


def authorize_local_call(
    *,
    payload: bytes,
    profile: OllamaEvidencePreflight,
    config: dict,
    folder: Path,
    calls: dict,
    prompt_version: str,
    authorization_id: str,
    verify_runtime,
):
    (folder / "prepared-request.json").write_bytes(payload)
    # No authorization until the exact request has a fresh own-runtime check.
    verify_runtime(
        folder / "prepared-request.json",
        Path(config["observations_path"]),
        folder / "runtime",
        prompt_version=prompt_version,
    )
    check = RuntimeTokenCheck.model_validate_json((folder / "runtime/token-check.json").read_bytes())
    expected = RuntimeIdentity.model_validate(config["identity"])
    if (
        check.identity.model_name != profile.model_name
        or check.identity.model_digest != profile.observed_model_digest
        or check.identity.template_sha256 != profile.observed_template_sha256
        or check.identity.ollama_version != profile.observed_ollama_version
    ):
        raise ValueError("A friss runtime nem a szerver által rögzített profilhoz tartozik.")
    if check.identity.model_dump(exclude={"runner_pid", "runner_port"}) != expected.model_dump(
        exclude={"runner_pid", "runner_port"}
    ):
        raise ValueError("Megváltozott modell vagy runtime; generálás blokkolva.")
    if check.decision(payload, check.identity) != "CONTEXT_FITS_GENERATION_DISABLED":
        raise ValueError("A teljes kérés nem fér az ellenőrzött tokenkeretbe.")
    checked = time.monotonic()
    save(
        folder / "authorization.json",
        {
            "request_sha256": hashlib.sha256(payload).hexdigest(),
            "maximum_generations": 1,
            "prompt_version": prompt_version,
            "think": profile.think,
            "runtime_check": check.model_dump(mode="json"),
        },
    )

    def verify(actual):
        with (folder / "authorization.consumed").open("x") as stream:
            stream.write(hashlib.sha256(actual).hexdigest())
        if actual != payload or time.monotonic() - checked > 10:
            raise ValueError("Lejárt vagy megváltozott kérés.")
        return check, check.identity

    def observe(request, raw):
        if json.dumps(request).encode() != payload:
            raise ValueError("Eltérő adapterkérés")
        if raw is None:
            with (folder / "generation.claimed").open("x") as stream:
                stream.write(hashlib.sha256(payload).hexdigest())
            calls["generation"] += 1
            (folder / "sent-request.json").write_bytes(payload)
        else:
            (folder / "raw-response.json").write_bytes(raw)

    return SingleUseOllamaCall(
        expected_payload=payload,
        verify_before_send=verify,
        observer=observe,
        authorization_id=authorization_id,
        expected_identity=expected,
    )
