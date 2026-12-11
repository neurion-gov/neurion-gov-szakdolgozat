import json
import socket
from collections.abc import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pydantic import ValidationError

from app.ai.base import (
    AIProviderOutputLimitError,
    AIProviderSchemaError,
    AIProviderTimeoutError,
    AIProviderUnavailableError,
    AIUsage,
    StructuredGenerateResult,
)
from app.ai.schemas import output_schema_for_prompt


class OllamaProvider:
    provider_name = "ollama"
    supports_structured_output = True

    def __init__(
        self,
        *,
        base_url: str,
        model_name: str,
        timeout_seconds: float,
        generation_options: dict | None = None,
        observer: Callable[[dict, bytes | None], None] | None = None,
        allow_truncation: bool | None = None,
        request_guard: Callable[[Request], None] | None = None,
        think: bool | None = None,
    ) -> None:
        if think is not None and type(think) is not bool:
            raise ValueError("think must be an explicit boolean or omitted")
        self.base_url = base_url.rstrip("/")
        self.model_name = model_name
        self.timeout_seconds = timeout_seconds
        self.generation_options = {"temperature": 0, **(generation_options or {})}
        self.observer = observer
        self.allow_truncation = allow_truncation
        self.request_guard = request_guard
        self.think = think

    def prepare_structured_request(
        self,
        *,
        system_instruction: str,
        user_input: str,
        prompt_version: str,
    ) -> Request:
        """Build the adapter's actual wire request without network access."""
        output_schema = output_schema_for_prompt(prompt_version)
        payload = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": user_input},
            ],
            "format": output_schema.model_json_schema(),
            "stream": False,
            "options": self.generation_options,
        }
        if self.allow_truncation is not None:
            payload["truncate"] = self.allow_truncation
        if self.think is not None:
            payload["think"] = self.think
        return Request(
            f"{self.base_url}/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

    def structured_generate(
        self,
        *,
        system_instruction: str,
        user_input: str,
        prompt_version: str,
    ) -> StructuredGenerateResult:
        request = self.prepare_structured_request(
            system_instruction=system_instruction, user_input=user_input, prompt_version=prompt_version
        )
        payload = json.loads(request.data)
        try:
            if self.request_guard:
                self.request_guard(request)
            if self.observer:
                self.observer(payload, None)
            with urlopen(request, timeout=self.timeout_seconds) as response:
                response_bytes = response.read()
            if self.observer:
                self.observer(payload, response_bytes)
        except TimeoutError as exc:
            raise AIProviderTimeoutError("Ollama request timed out") from exc
        except socket.timeout as exc:
            raise AIProviderTimeoutError("Ollama request timed out") from exc
        except HTTPError as exc:
            raise AIProviderUnavailableError(f"Ollama HTTP error {exc.code}") from exc
        except URLError as exc:
            raise AIProviderUnavailableError("Ollama is unavailable") from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise AIProviderSchemaError("Ollama response was not JSON") from exc
        return self.parse_structured_response(response_bytes, prompt_version=prompt_version)

    @staticmethod
    def parse_structured_response(response_bytes: bytes, *, prompt_version: str) -> StructuredGenerateResult:
        """Use the live parser for offline replay as well; never performs I/O."""
        output_schema = output_schema_for_prompt(prompt_version)
        try:
            data = json.loads(response_bytes.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise AIProviderSchemaError("Ollama response was not JSON") from exc

        try:
            if not isinstance(data, dict):
                raise AIProviderSchemaError("Ollama response envelope must be an object")
            if data.get("done_reason") == "length":
                raise AIProviderOutputLimitError("Ollama stopped at the configured output token limit")
            content = data["message"]["content"]
            output = output_schema.model_validate_json(content)
        except (KeyError, TypeError, json.JSONDecodeError, ValidationError) as exc:
            raise AIProviderSchemaError("Ollama response did not match the structured schema") from exc

        prompt_eval_count = data.get("prompt_eval_count")
        eval_count = data.get("eval_count")
        total_tokens = None
        if prompt_eval_count is not None and eval_count is not None:
            total_tokens = prompt_eval_count + eval_count

        return StructuredGenerateResult(
            output=output,
            usage=AIUsage(
                input_tokens=prompt_eval_count,
                output_tokens=eval_count,
                total_tokens=total_tokens,
            ),
        )
