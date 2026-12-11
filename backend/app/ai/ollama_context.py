"""Request-bound text-only runtime token checks; never authorize generation."""

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class RuntimeIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ollama_version: Literal["0.33.3"]
    model_name: str
    model_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    template_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    model_blob_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    runner_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    runner_pid: int = Field(gt=0, strict=True)
    runner_port: int = Field(gt=0, le=65535, strict=True)
    context_tokens: int = Field(gt=0, strict=True)
    model_context_tokens: int = Field(gt=0, strict=True)


class RuntimeTokenCheck(BaseModel):
    """A local observation, not a portable certificate or a live-call capability."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal["ollama_runtime_token_check_v1"] = "ollama_runtime_token_check_v1"
    identity: RuntimeIdentity
    request_sha256: str
    rendered_prompt_sha256: str
    tokens_sha256: str
    input_tokens: int = Field(ge=0, strict=True)
    reserved_output_tokens: int = Field(gt=0, strict=True)
    think: bool | None = Field(default=None, strict=True)
    extra_context_slots: Literal[1] = 1
    tokenization: Literal["same_running_llama_server_add_special_true_parse_special_true"] = (
        "same_running_llama_server_add_special_true_parse_special_true"
    )
    generation_allowed: Literal[False] = False

    @property
    def required_tokens(self) -> int:
        return self.input_tokens + self.reserved_output_tokens + self.extra_context_slots

    def decision(self, request_payload: bytes, current_identity: RuntimeIdentity) -> str:
        if sha256(request_payload) != self.request_sha256:
            return "REQUEST_CHANGED"
        if current_identity != self.identity:
            return "RUNTIME_IDENTITY_CHANGED"
        request = checked_text_request(request_payload)
        if request.get("think") != self.think:
            return "THINK_MODE_MISMATCH"
        if request["model"] != current_identity.model_name:
            return "MODEL_MISMATCH"
        if request["options"]["num_predict"] != self.reserved_output_tokens:
            return "OUTPUT_RESERVATION_CHANGED"
        effective_context = min(
            request["options"]["num_ctx"], current_identity.context_tokens, current_identity.model_context_tokens
        )
        return (
            "CONTEXT_FITS_GENERATION_DISABLED" if self.required_tokens <= effective_context else "TOKEN_CONTEXT_LIMIT"
        )


def checked_text_request(payload: bytes) -> dict:
    request = json.loads(payload)
    # This audited path supports plain text only, without extra rendering branches.
    required = {"model", "messages", "format", "stream", "options", "truncate"}
    if set(request) not in (required, required | {"think"}):
        raise ValueError("Unsupported request fields")
    if "think" in request and type(request["think"]) is not bool:
        raise ValueError("think must be an explicit boolean")
    if request["stream"] is not False or request["truncate"] is not False:
        raise ValueError("Streaming or truncating request is unsupported")
    if not isinstance(request["format"], dict):
        raise ValueError("A structured output schema is required")
    messages = request["messages"]
    if not isinstance(messages, list) or len(messages) != 2:
        raise ValueError("Expected one system and one user message")
    for message, role in zip(messages, ("system", "user"), strict=True):
        if set(message) != {"role", "content"} or message["role"] != role or not isinstance(message["content"], str):
            raise ValueError("Unsupported message or media")
    for key in ("num_ctx", "num_predict"):
        if type(request["options"].get(key)) is not int or request["options"][key] <= 0:
            raise ValueError("Explicit positive context/output tokens required")
    return request


def render_only_payload(payload: bytes) -> bytes:
    request = checked_text_request(payload)
    return json.dumps({**request, "_debug_render_only": True}).encode("utf-8")


def token_check(
    *, payload: bytes, rendered_prompt: str, tokens: list[int], identity: RuntimeIdentity
) -> RuntimeTokenCheck:
    request = checked_text_request(payload)
    if not rendered_prompt or not tokens or any(type(token) is not int or token < 0 for token in tokens):
        raise ValueError("A nonempty runtime rendering and actual token IDs are required")
    return RuntimeTokenCheck(
        identity=identity,
        request_sha256=sha256(payload),
        rendered_prompt_sha256=sha256(rendered_prompt.encode("utf-8")),
        tokens_sha256=sha256(json.dumps(tokens, separators=(",", ":")).encode()),
        input_tokens=len(tokens),
        reserved_output_tokens=request["options"]["num_predict"],
        think=request.get("think"),
    )
