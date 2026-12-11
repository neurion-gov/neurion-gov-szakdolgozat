from dataclasses import dataclass
from typing import Protocol

from app.ai.schemas import StructuredOutput


class AIProviderError(Exception):
    error_code = "provider_error"
    user_message = "Az AI szolgáltató hibát jelzett."


class AIProviderConfigurationError(AIProviderError):
    error_code = "provider_not_configured"
    user_message = "Az AI szolgáltató nincs megfelelően konfigurálva."


class AIProviderUnavailableError(AIProviderError):
    error_code = "provider_unavailable"
    user_message = "Az AI szolgáltató jelenleg nem érhető el."


class AIProviderTimeoutError(AIProviderError):
    error_code = "provider_timeout"
    user_message = "Az AI szolgáltató válasza túllépte az időkorlátot."


class AIProviderSchemaError(AIProviderError):
    error_code = "schema_validation_failed"
    user_message = "Az AI válasza nem felelt meg a várt strukturált sémának."


class AIProviderOutputLimitError(AIProviderError):
    error_code = "output_limit_exceeded"
    user_message = "Az AI strukturált válasza elérte a kimeneti korlátot; a hiányos eredmény nem használható."


class AIProviderRefusalError(AIProviderError):
    error_code = "provider_refusal"
    user_message = "A szolgáltató megtagadta a választ; nem keletkezett elfogadott állítás."


@dataclass(frozen=True)
class AIUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    estimated_cost: float | None = None


@dataclass(frozen=True)
class StructuredGenerateResult:
    output: StructuredOutput
    usage: AIUsage


class AIProvider(Protocol):
    provider_name: str
    model_name: str
    supports_structured_output: bool

    def structured_generate(
        self,
        *,
        system_instruction: str,
        user_input: str,
        prompt_version: str,
    ) -> StructuredGenerateResult: ...
