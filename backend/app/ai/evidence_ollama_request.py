"""Ollama request preparation; optional request-bound runtime observation, never generation."""

import hashlib
import json
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ai.ollama_context import RuntimeIdentity, RuntimeTokenCheck
from app.ai.ollama_provider import OllamaProvider
from app.prompts.evidence_analysis import PROMPT_VERSION, SYSTEM_INSTRUCTION

WORKFLOW_VERSION = "source_evidence_ollama_preflight_v1"


class OllamaEvidencePreflight(BaseModel):
    # Defaults and restored values must use the same types before wire hashing.
    model_config = ConfigDict(extra="forbid", frozen=True, validate_default=True)

    profile_version: Literal["ollama_evidence_preflight_v1"] = "ollama_evidence_preflight_v1"
    model_name: str = Field(default="qwen2.5:14b", min_length=1)
    # Observations, NOT certification of the running server or request token count.
    observed_model_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    observed_template_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    observed_ollama_version: str = Field(min_length=1)
    max_request_bytes: int = Field(default=100_000, gt=0, strict=True)
    context_tokens: int = Field(default=32768, gt=0, strict=True)
    reserved_output_tokens: int = Field(default=6144, gt=0, strict=True)
    temperature: float = Field(default=0, ge=0, allow_inf_nan=False)
    seed: int = Field(default=42, strict=True)
    timeout_seconds: float = Field(default=180, gt=0, allow_inf_nan=False)
    think: bool | None = Field(default=None, strict=True)
    live_provider_context_verified: Literal[False] = False

    def provider(self) -> OllamaProvider:
        return OllamaProvider(
            base_url="http://127.0.0.1:11434",
            model_name=self.model_name,
            timeout_seconds=self.timeout_seconds,
            allow_truncation=False,
            think=self.think,
            generation_options={
                "temperature": self.temperature,
                "seed": self.seed,
                "num_ctx": self.context_tokens,
                "num_predict": self.reserved_output_tokens,
            },
        )


@dataclass(frozen=True)
class OllamaRequestPreflight:
    payload: bytes
    stop_code: str
    request_url: str
    timeout_seconds: float
    runtime_check: RuntimeTokenCheck | None = None

    def metadata(self, profile: OllamaEvidencePreflight) -> dict:
        verified = self.runtime_check is not None
        return {
            "format_version": "ollama_chat_json_preflight_v1",
            "sha256": hashlib.sha256(self.payload).hexdigest(),
            "byte_size": len(self.payload),
            "method": "POST",
            "request_url": self.request_url,
            "content_type": "application/json",
            "timeout_seconds": self.timeout_seconds,
            "context_profile": profile.model_dump(),
            "think": json.loads(self.payload).get("think"),
            "input_tokens": self.runtime_check.input_tokens if verified else None,
            "required_total_tokens": self.runtime_check.required_tokens if verified else None,
            "reserved_output_tokens": profile.reserved_output_tokens,
            "live_template_verified": verified,
            "live_provider_context_verified": False,
            "runtime_input_token_count_verified": verified,
            "runtime_context_fits": self.stop_code == "CONTEXT_FITS_GENERATION_DISABLED" if verified else None,
            "runtime_token_check": self.runtime_check.model_dump() if verified else None,
            "generation_allowed": False,
            "stop_code": self.stop_code,
            "missing_verification": []
            if verified
            else [
                "Runtime-compatible tokenizer with vocabulary, merges and special-token rules",
                "Exact server renderer/chat-template parity including assistant prefix and system handling",
                "Structured-output schema handling and full rendered input token accounting",
                "Request-bound verified input count plus reserved output within the live context limit",
            ],
        }


def prepare_ollama_evidence_request(
    *,
    user_input: str,
    profile: OllamaEvidencePreflight,
    runtime_check: RuntimeTokenCheck | None = None,
    current_identity: RuntimeIdentity | None = None,
    prompt_version: str = PROMPT_VERSION,
) -> OllamaRequestPreflight:
    instruction = SYSTEM_INSTRUCTION
    if prompt_version == "case_source_evidence_analysis_v1":
        from app.prompts.case_evidence_analysis import SYSTEM_INSTRUCTION as case_instruction

        instruction = case_instruction
    elif prompt_version in ("case_source_evidence_review_v1", "case_source_evidence_review_v2"):
        from app.prompts.case_evidence_ai_review import system_instruction_for_prompt

        instruction = system_instruction_for_prompt(prompt_version)
    elif prompt_version != PROMPT_VERSION:
        raise ValueError("Unsupported evidence prompt")
    provider = profile.provider()
    request = provider.prepare_structured_request(
        system_instruction=instruction,
        user_input=user_input,
        prompt_version=prompt_version,
    )
    payload = request.data
    if len(payload) > profile.max_request_bytes:
        code = "REQUEST_BYTE_LIMIT"
    elif profile.reserved_output_tokens >= profile.context_tokens:
        code = "OLLAMA_OUTPUT_RESERVATION_EXCEEDS_CONTEXT"
    else:
        # Neither metadata observations nor a byte limit can authorize generation.
        code = "UNVERIFIED_PROVIDER_CONTEXT"
    accepted_check = None
    if code == "UNVERIFIED_PROVIDER_CONTEXT" and (runtime_check is not None or current_identity is not None):
        if runtime_check is None or current_identity is None:
            code = "MISSING_CURRENT_RUNTIME_IDENTITY"
        elif (
            current_identity.model_name != profile.model_name
            or current_identity.model_digest != profile.observed_model_digest
            or current_identity.template_sha256 != profile.observed_template_sha256
            or current_identity.ollama_version != profile.observed_ollama_version
        ):
            code = "PROFILE_RUNTIME_IDENTITY_MISMATCH"
        else:
            code = runtime_check.decision(payload, current_identity)
            if code in {"CONTEXT_FITS_GENERATION_DISABLED", "TOKEN_CONTEXT_LIMIT"}:
                accepted_check = runtime_check
    return OllamaRequestPreflight(payload, code, request.full_url, provider.timeout_seconds, accepted_check)
