"""Mock-only formatting/budget contract. No tokenizer or live-provider capability claim."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ai.schemas import output_schema_for_prompt
from app.services.evidence_package import canonical_json

FORMAT_VERSION = "mock_structured_json_v1"


class MockContextProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    profile_version: Literal["mock_codepoint_budget_v1"] = "mock_codepoint_budget_v1"
    format_version: Literal["mock_structured_json_v1"] = FORMAT_VERSION
    measurement: Literal["MOCK_UNICODE_CODEPOINTS_NOT_TOKENS"] = "MOCK_UNICODE_CODEPOINTS_NOT_TOKENS"
    max_request_bytes: int = Field(default=100_000, gt=0, strict=True)
    context_units: int = Field(default=100_000, gt=0, strict=True)
    reserved_output_units: int = Field(default=4096, gt=0, strict=True)
    live_provider_context_verified: Literal[False] = False


def format_mock_request(
    *, model: str, system_instruction: str, user_input: str, prompt_version: str, output_units: int
) -> bytes:
    return canonical_json(
        {
            "provider": "mock",
            "model": model,
            "format_version": FORMAT_VERSION,
            "prompt_version": prompt_version,
            "messages": [
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": user_input},
            ],
            "output_schema": output_schema_for_prompt(prompt_version).model_json_schema(),
            "reserved_output_mock_units": output_units,
        }
    )
