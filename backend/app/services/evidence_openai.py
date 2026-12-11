"""Explicit cloud handoff, conservative local estimates and durable per-attempt reservations."""

import fcntl
import hashlib
import json
import math
import os
import time
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from app.ai.openai_provider import OpenAIProvider
from app.core.config import get_settings
from app.services.evidence_local import save
from app.services.evidence_package import canonical_json


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def contains_credential(raw: bytes, key: str) -> bool:
    if not key:
        return False
    if key.encode() in raw:
        return True

    def inspect(value, depth=0):
        if isinstance(value, str):
            if key in value:
                return True
            # Chat content may itself be a JSON string inside the HTTP JSON envelope.
            if depth < 4:
                try:
                    return inspect(json.loads(value), depth + 1)
                except ValueError:
                    pass
        elif isinstance(value, dict):
            return any(inspect(k, depth) or inspect(v, depth) for k, v in value.items())
        elif isinstance(value, list):
            return any(inspect(v, depth) for v in value)
        return False

    try:
        return inspect(json.loads(raw))
    except ValueError:
        return False


class OpenAIBlocked(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__("Az OpenAI-küldés blokkolva: " + code)


class OpenAIProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    version: Literal["case_openai_profile_v1"]
    purpose: Literal["live", "synthetic_fixture"]
    model: str = Field(min_length=1, max_length=128)
    allowed_response_models: list[str] = Field(min_length=1, max_length=10)
    context_tokens: int = Field(gt=1024)
    max_output_tokens: int = Field(ge=256)
    output_limit_parameter: Literal["max_completion_tokens"]
    structured_outputs_supported: Literal[True]
    parameters_source: str = Field(min_length=1)
    context_source: str = Field(min_length=1)
    temperature: float | None = Field(ge=0, le=2)
    service_tier: Literal["default"] | None = None
    timeout_seconds: float = Field(gt=0, le=180)
    input_usd_per_million: Decimal = Field(gt=0)
    output_usd_per_million: Decimal = Field(gt=0)
    pricing_source: str = Field(min_length=1)
    pricing_date: date
    per_request_limit_usd: Decimal = Field(gt=0)
    total_limit_usd: Decimal = Field(gt=0)
    budget_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    estimate_method: Literal["utf8_envelope_allowance_v1"]
    local_estimate_risk_acknowledged: Literal[True]
    input_margin_percent: int = Field(ge=25, le=100)
    overhead_tokens: int = Field(ge=1024)
    max_request_bytes: int = Field(ge=1024, le=200000)

    @model_validator(mode="after")
    def coherent_limits(self):
        if self.max_output_tokens + self.overhead_tokens >= self.context_tokens:
            raise ValueError("Output and overhead leave no input capacity")
        if self.per_request_limit_usd > self.total_limit_usd:
            raise ValueError("Per-request limit exceeds total limit")
        if any(not name.strip() for name in self.allowed_response_models) or not self.model.strip():
            raise ValueError("Empty model identity")
        return self

    def fingerprint(self):
        return digest(canonical_json(self.model_dump(mode="json")))

    @model_serializer(mode="wrap")
    def preserve_legacy_profile(self, handler):
        data = handler(self)
        if self.service_tier is None:
            data.pop("service_tier", None)
        return data

    def provider(self, *, api_key="", **kwargs):
        return OpenAIProvider(
            api_key=api_key,
            model_name=self.model,
            timeout_seconds=self.timeout_seconds,
            max_output_tokens=self.max_output_tokens,
            temperature=self.temperature,
            service_tier=self.service_tier,
            require_response_metadata=True,
            **kwargs,
        )


class BudgetContinuation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    version: Literal["frozen_budget_continuation_v1"]
    prior_profile: OpenAIProfile
    prior_request_id: UUID
    prior_result_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    prior_ledger_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    prior_reserved_usd: Decimal = Field(gt=0)
    attempt_id: UUID

    def check_profile(self, profile):
        if (
            profile.model_dump(mode="json", exclude={"total_limit_usd"})
            != self.prior_profile.model_dump(mode="json", exclude={"total_limit_usd"})
            or profile.total_limit_usd <= self.prior_profile.total_limit_usd
            or self.attempt_id == self.prior_request_id
        ):
            raise OpenAIBlocked("INVALID_BUDGET_CONTINUATION")


def continuation_entries(profile, continuation, raw):
    continuation.check_profile(profile)
    if digest(raw) != continuation.prior_ledger_sha256:
        raise OpenAIBlocked("CONTINUATION_LEDGER_CHANGED")
    try:
        entries = [json.loads(line) for line in raw.splitlines() if line.strip()]
        if (
            len(entries) != 1
            or entries[0]["profile_sha256"] != continuation.prior_profile.fingerprint()
            or entries[0]["request_id"] != str(continuation.prior_request_id)
            or Decimal(entries[0]["reservation_usd"]) != continuation.prior_reserved_usd
        ):
            raise OpenAIBlocked("INVALID_CONTINUATION_PREDECESSOR")
    except (ValueError, KeyError, TypeError, InvalidOperation):
        raise OpenAIBlocked("INVALID_CONTINUATION_PREDECESSOR") from None
    return entries


def inspect_continuation_budget(profile, continuation, path):
    if path.with_suffix(".blocked").exists():
        raise OpenAIBlocked("BUDGET_RECONCILIATION_REQUIRED")
    try:
        with path.open("rb") as stream:
            fcntl.flock(stream, fcntl.LOCK_SH)
            entries = continuation_entries(profile, continuation, stream.read())
    except OSError:
        raise OpenAIBlocked("CONTINUATION_LEDGER_MISSING") from None
    planned = reservation_cost(profile)
    total = continuation.prior_reserved_usd + planned
    if total > profile.total_limit_usd or planned > profile.per_request_limit_usd:
        raise OpenAIBlocked("TOTAL_BUDGET")
    return {
        "prior_reserved_usd": str(continuation.prior_reserved_usd),
        "planned_reservation_usd": str(planned),
        "planned_total_usd": str(total),
        "prior_request_sha256": entries[0].get("request_sha256"),
        "prior_authorization_sha256": entries[0].get("authorization_sha256"),
    }


def load_profile(*, env_name="EVIDENCE_OPENAI_CONFIG") -> OpenAIProfile:
    path = os.environ.get(env_name)
    if not path:
        raise OpenAIBlocked("MISSING_PROFILE")
    try:
        return OpenAIProfile.model_validate_json(Path(path).read_bytes())
    except (ValueError, OSError):
        raise OpenAIBlocked("INVALID_PROFILE") from None


def get_openai_transport():
    """Production always uses the existing adapter transport. Demo overrides this dependency only."""
    return None


def budget_path(profile):
    return get_settings().upload_storage_dir / "openai-budgets" / (profile.budget_id + ".jsonl")


def cost(profile, inputs, outputs):
    return (
        Decimal(inputs) * profile.input_usd_per_million + Decimal(outputs) * profile.output_usd_per_million
    ) / Decimal(1000000)


def reservation_cost(profile):
    return max(
        cost(profile, profile.context_tokens, 0),
        cost(profile, profile.context_tokens - profile.max_output_tokens, profile.max_output_tokens),
    )


def estimate(payload: bytes, profile: OpenAIProfile):
    if len(payload) > profile.max_request_bytes:
        raise OpenAIBlocked("REQUEST_BYTE_LIMIT")
    # A deliberately conservative size allowance, NOT a tokenizer or provider runtime count.
    inputs = math.ceil(len(payload) * (100 + profile.input_margin_percent) / 100) + profile.overhead_tokens
    if inputs + profile.max_output_tokens > profile.context_tokens:
        raise OpenAIBlocked("ESTIMATED_CONTEXT_LIMIT")
    estimated = cost(profile, inputs, profile.max_output_tokens)
    # Reserve the full configured context envelope, not the uncertain local estimate.
    reserved = reservation_cost(profile)
    if reserved > profile.per_request_limit_usd:
        raise OpenAIBlocked("PER_REQUEST_BUDGET")
    return {
        "method": profile.estimate_method,
        "request_bytes": len(payload),
        "estimated_input_tokens": inputs,
        "reserved_output_tokens": profile.max_output_tokens,
        "context_tokens": profile.context_tokens,
        "input_margin_percent": profile.input_margin_percent,
        "overhead_tokens": profile.overhead_tokens,
        "provider_runtime_verified": False,
        "exact_input_tokens": None,
        "estimated_cost_usd": str(estimated),
        "reservation_usd": str(reserved),
    }


def reserve(profile, binding, amount, *, continuation=None):
    path = budget_path(profile)
    if path.with_suffix(".blocked").exists():
        raise OpenAIBlocked("BUDGET_RECONCILIATION_REQUIRED")
    if continuation is not None and not path.is_file():
        raise OpenAIBlocked("CONTINUATION_LEDGER_MISSING")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("a+", encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        if path.with_suffix(".blocked").exists():
            raise OpenAIBlocked("BUDGET_RECONCILIATION_REQUIRED")
        stream.seek(0)
        try:
            raw = stream.read()
            if continuation is not None:
                if binding["request_id"] != str(continuation.attempt_id) or amount != reservation_cost(profile):
                    raise OpenAIBlocked("CONTINUATION_ATTEMPT_MISMATCH")
                entries = continuation_entries(profile, continuation, raw.encode())
            else:
                entries = [json.loads(line) for line in raw.splitlines() if line.strip()]
            if continuation is None and any(e["profile_sha256"] != profile.fingerprint() for e in entries):
                raise OpenAIBlocked("BUDGET_PROFILE_CHANGED")
            if any(e["request_id"] == binding["request_id"] for e in entries):
                raise OpenAIBlocked("BUDGET_REQUEST_ALREADY_USED")
            amounts = [Decimal(e["reservation_usd"]) for e in entries]
            if any(not a.is_finite() or a <= 0 for a in amounts):
                raise OpenAIBlocked("INVALID_BUDGET_LEDGER")
            total = sum(amounts, Decimal(0))
        except OpenAIBlocked:
            raise
        except (ValueError, KeyError, TypeError, InvalidOperation):
            raise OpenAIBlocked("INVALID_BUDGET_LEDGER") from None
        if total + amount > profile.total_limit_usd:
            raise OpenAIBlocked("TOTAL_BUDGET")
        entry = {**binding, "profile_sha256": profile.fingerprint(), "reservation_usd": str(amount)}
        stream.seek(0, 2)
        stream.write(json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    return str(total + amount)


def profile_status(*, profile_loader=None):
    try:
        profile = (profile_loader or load_profile)()
        path = budget_path(profile)
        if path.with_suffix(".blocked").exists():
            raise OpenAIBlocked("BUDGET_RECONCILIATION_REQUIRED")
        total = Decimal(0)
        if path.exists():
            with path.open() as stream:
                fcntl.flock(stream, fcntl.LOCK_SH)
                entries = [json.loads(line) for line in stream if line.strip()]
            if any(e["profile_sha256"] != profile.fingerprint() for e in entries):
                raise OpenAIBlocked("BUDGET_PROFILE_CHANGED")
            amounts = [Decimal(e["reservation_usd"]) for e in entries]
            if any(not a.is_finite() or a <= 0 for a in amounts):
                raise OpenAIBlocked("INVALID_BUDGET_LEDGER")
            total = sum(amounts, Decimal(0))
        reservation = reservation_cost(profile)
        return {
            "ready": reservation <= profile.per_request_limit_usd and total + reservation <= profile.total_limit_usd,
            "model": profile.model,
            "profile_sha256": profile.fingerprint(),
            "purpose": profile.purpose,
            "per_request_limit_usd": str(profile.per_request_limit_usd),
            "total_limit_usd": str(profile.total_limit_usd),
            "reserved_total_usd": str(total),
            "estimate_method": profile.estimate_method,
            "provider_runtime_verified": False,
            "message": "HELYETTESÍTETT HTTP · nincs felhőhívás"
            if profile.purpose == "synthetic_fixture"
            else "OpenAI · külső adatküldés",
        }
    except (OpenAIBlocked, ValueError, OSError, KeyError, TypeError, InvalidOperation) as exc:
        return {"ready": False, "message": str(exc) if isinstance(exc, OpenAIBlocked) else "Érvénytelen költségnapló."}


def authorize_openai_call(
    *,
    user,
    system,
    prompt_version,
    scope,
    folder,
    calls,
    transport,
    verify_scope,
    profile,
    prepared_payload=None,
    budget_continuation=None,
    profile_loader=None,
):
    fixture = profile.purpose == "synthetic_fixture"
    if fixture != (transport is not None):
        raise OpenAIBlocked("TRANSPORT_PROFILE_MISMATCH")
    payload = profile.provider().prepare_structured_request(
        system_instruction=system, user_input=user, prompt_version=prompt_version
    )
    if prepared_payload is not None:
        if prepared_payload != payload:
            raise OpenAIBlocked("PREPARED_REQUEST_MISMATCH")
        payload = prepared_payload
    key = "synthetic-http-placeholder" if fixture else get_settings().openai_api_key
    if contains_credential(payload, key):
        raise OpenAIBlocked("SECRET_IN_REQUEST")
    (folder / "prepared-request.json").write_bytes(payload)
    check = estimate(payload, profile)
    binding = {
        "request_id": folder.name,
        "request_sha256": digest(payload),
        "model": profile.model,
        "profile_sha256": profile.fingerprint(),
        "prompt_version": prompt_version,
        "data_scope": scope,
    }
    if budget_continuation is not None:
        binding["budget_continuation_sha256"] = digest(canonical_json(budget_continuation.model_dump(mode="json")))
    binding["authorization_sha256"] = digest(canonical_json(binding))
    if not key:
        raise OpenAIBlocked("MISSING_API_KEY")
    verify_scope()
    total = reserve(profile, binding, Decimal(check["reservation_usd"]), continuation=budget_continuation)
    save(folder / "authorization.json", binding)
    save(folder / "context-cost-estimate.json", check)
    checked_at = time.monotonic()

    def guard(actual):
        if (
            actual != payload
            or (profile_loader or load_profile)().fingerprint() != profile.fingerprint()
            or time.monotonic() - checked_at > 30
        ):
            raise OpenAIBlocked("AUTHORIZATION_REQUEST_CHANGED_OR_EXPIRED")
        if json.loads((folder / "authorization.json").read_bytes()) != binding:
            raise OpenAIBlocked("AUTHORIZATION_CHANGED")
        verify_scope()
        if budget_path(profile).with_suffix(".blocked").exists():
            raise OpenAIBlocked("BUDGET_RECONCILIATION_REQUIRED")
        if budget_continuation is not None:
            with budget_path(profile).open("rb") as stream:
                fcntl.flock(stream, fcntl.LOCK_SH)
                lines = stream.read().splitlines(keepends=True)
            continuation_entries(profile, budget_continuation, b"".join(lines[:-1]))
            expected = {**binding, "profile_sha256": profile.fingerprint(), "reservation_usd": check["reservation_usd"]}
            if not lines or json.loads(lines[-1]) != expected:
                raise OpenAIBlocked("CONTINUATION_LEDGER_CHANGED")
        try:
            with (folder / "authorization.consumed").open("x") as stream:
                stream.write(binding["authorization_sha256"])
        except FileExistsError:
            raise OpenAIBlocked("AUTHORIZATION_ALREADY_USED") from None

    def observe(request, raw):
        if canonical_json(request) != canonical_json(json.loads(payload)):
            raise OpenAIBlocked("ADAPTER_REQUEST_CHANGED")
        if raw is None:
            (folder / "sent-request.json").write_bytes(payload)
            calls["http_fixture" if fixture else "generation"] = (
                calls.get("http_fixture" if fixture else "generation", 0) + 1
            )
        else:
            if contains_credential(raw, key):
                save(
                    folder / "response-body-withheld.json",
                    {
                        "sha256": digest(raw),
                        "bytes": len(raw),
                        "reason": "API_CREDENTIAL_ECHO",
                    },
                )
                raise OpenAIBlocked("SECRET_IN_PROVIDER_RESPONSE")
            (folder / "raw-response.json").write_bytes(raw)

    metadata = {
        "profile": profile.model_dump(mode="json"),
        "profile_sha256": profile.fingerprint(),
        "authorization_sha256": binding["authorization_sha256"],
        "data_scope": scope,
        "transport_origin": "SUBSTITUTED_HTTP" if fixture else "OPENAI_API",
        "context_cost_estimate": check,
        "reserved_total_usd": total,
    }
    return (
        profile.provider(
            api_key=key,
            request_guard=guard,
            observer=observe,
            diagnostic_observer=lambda data: save(folder / "error-diagnostics.json", data),
            transport=transport,
        ),
        payload,
        metadata,
    )


def capture_response_metadata(folder: Path, metadata: dict):
    for name, field in (
        ("prepared-request.json", "sha256"),
        ("sent-request.json", "sent_request_sha256"),
        ("raw-response.json", "raw_response_sha256"),
    ):
        if (folder / name).exists():
            metadata[field] = digest((folder / name).read_bytes())
    metadata["single_use_consumed"] = (folder / "authorization.consumed").exists()
    if (folder / "raw-response.json").exists():
        try:
            raw = json.loads((folder / "raw-response.json").read_bytes())
            metadata["response_id"] = raw.get("id")
            metadata["returned_model"] = raw.get("model")
            metadata["returned_service_tier"] = raw.get("service_tier")
            metadata["finish_reason"] = (raw.get("choices") or [{}])[0].get("finish_reason")
            metadata["usage"] = raw.get("usage")
            profile = OpenAIProfile.model_validate(metadata["profile"])
            usage = raw.get("usage") or {}
            if all(type(usage.get(k)) is int and usage[k] >= 0 for k in ("prompt_tokens", "completion_tokens")):
                actual = cost(profile, usage["prompt_tokens"], usage["completion_tokens"])
                metadata["reported_usage_cost_usd"] = str(actual)
                if (
                    actual > Decimal(metadata["context_cost_estimate"]["reservation_usd"])
                    or usage["prompt_tokens"] + usage["completion_tokens"] > profile.context_tokens
                    or usage["completion_tokens"] > profile.max_output_tokens
                ):
                    marker = budget_path(profile).with_suffix(".blocked")
                    try:
                        with marker.open("x") as stream:
                            stream.write("Provider usage exceeded the approved profile; reconcile manually.\n")
                    except FileExistsError:
                        pass
                    metadata["provider_limit_violation"] = True
        except (ValueError, TypeError, AttributeError, IndexError, KeyError):
            metadata["raw_response_parse_error"] = True
