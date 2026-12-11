import json
import re
import socket
import ssl
from collections.abc import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pydantic import ValidationError

from app.ai.base import (
    AIProviderConfigurationError,
    AIProviderOutputLimitError,
    AIProviderRefusalError,
    AIProviderSchemaError,
    AIProviderTimeoutError,
    AIProviderUnavailableError,
    AIUsage,
    StructuredGenerateResult,
)
from app.ai.schemas import output_schema_for_prompt


class OpenAIProvider:
    provider_name = "openai"
    supports_structured_output = True

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str,
        timeout_seconds: float,
        max_output_tokens: int | None = None,
        temperature: float | None = 0,
        service_tier: str | None = None,
        request_guard: Callable[[bytes], None] | None = None,
        observer: Callable[[dict, bytes | None], None] | None = None,
        diagnostic_observer: Callable[[dict], None] | None = None,
        transport=None,
        require_response_metadata: bool = False,
    ) -> None:
        self.api_key = api_key
        self.model_name = model_name
        self.timeout_seconds = timeout_seconds
        self.max_output_tokens = max_output_tokens
        self.temperature = temperature
        if service_tier not in (None, "default"):
            raise AIProviderConfigurationError("Only explicit default service tier is supported")
        self.service_tier = service_tier
        self.request_guard = request_guard
        self.observer = observer
        self.diagnostic_observer = diagnostic_observer
        self.transport = transport
        self.require_response_metadata = require_response_metadata

    def prepare_structured_request(self, *, system_instruction: str, user_input: str, prompt_version: str) -> bytes:
        """Exact API body, without credentials or headers; no network operation."""
        output_schema = output_schema_for_prompt(prompt_version)
        payload = {
            "model": self.model_name,
            "messages": [{"role": "system", "content": system_instruction}, {"role": "user", "content": user_input}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": prompt_version,
                    "schema": strict_output_schema(output_schema.model_json_schema()),
                    "strict": True,
                },
            },
        }
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        if self.max_output_tokens is not None:
            payload["max_completion_tokens"] = self.max_output_tokens
            payload["store"] = False
        if self.service_tier is not None:
            payload["service_tier"] = self.service_tier
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    def structured_generate(
        self,
        *,
        system_instruction: str,
        user_input: str,
        prompt_version: str,
    ) -> StructuredGenerateResult:
        payload = self.prepare_structured_request(
            system_instruction=system_instruction, user_input=user_input, prompt_version=prompt_version
        )
        return self.send_prepared(payload, prompt_version=prompt_version)

    def send_prepared(self, payload: bytes, *, prompt_version: str) -> StructuredGenerateResult:
        if not self.api_key:
            raise AIProviderConfigurationError("OPENAI_API_KEY is missing")
        decoded = json.loads(payload)
        if decoded["model"] != self.model_name or decoded["response_format"]["json_schema"]["name"] != prompt_version:
            raise AIProviderConfigurationError("Prepared request does not match this provider")
        if self.request_guard:
            self.request_guard(payload)
        if self.observer:
            self.observer(decoded, None)
        request = Request(
            "https://api.openai.com/v1/chat/completions",
            data=payload,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )

        try:
            with (self.transport or urlopen)(request, timeout=self.timeout_seconds) as response:
                raw = response.read()
            if self.observer:
                self.observer(decoded, raw)
        except TimeoutError as exc:
            self._observe_error(exc)
            raise AIProviderTimeoutError("OpenAI request timed out") from exc
        except socket.timeout as exc:
            self._observe_error(exc)
            raise AIProviderTimeoutError("OpenAI request timed out") from exc
        except HTTPError as exc:
            self._observe_error(exc)
            if self.observer:
                self.observer(decoded, exc.read())
            raise AIProviderUnavailableError(f"OpenAI HTTP error {exc.code}") from exc
        except URLError as exc:
            self._observe_error(exc)
            raise AIProviderUnavailableError("OpenAI is unavailable") from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise AIProviderSchemaError("OpenAI response was not JSON") from exc

        return self.parse_structured_response(
            raw, prompt_version=prompt_version, require_metadata=self.require_response_metadata
        )

    def _observe_error(self, exc):
        if self.diagnostic_observer is not None:
            try:
                self.diagnostic_observer(safe_error_diagnostics(exc, api_key=self.api_key))
            except Exception:
                # An optional diagnostic sink must not replace the original provider failure.
                pass

    @staticmethod
    def parse_structured_response(
        raw: bytes, *, prompt_version: str, require_metadata: bool = False
    ) -> StructuredGenerateResult:
        output_schema = output_schema_for_prompt(prompt_version)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise AIProviderSchemaError("OpenAI response was not JSON") from exc
        try:
            if not isinstance(data, dict):
                raise TypeError("Expected response object")
            if not isinstance(data["choices"][0], dict) or not isinstance(data["choices"][0]["message"], dict):
                raise TypeError("Invalid choice/message")
            if data["choices"][0].get("finish_reason") == "length":
                raise AIProviderOutputLimitError("OpenAI stopped at the configured output token limit")
            if (
                data["choices"][0]["message"].get("refusal")
                or data["choices"][0].get("finish_reason") == "content_filter"
            ):
                raise AIProviderRefusalError("OpenAI refused this request")
            if require_metadata:
                if (
                    type(data.get("id")) is not str
                    or not data["id"]
                    or type(data.get("model")) is not str
                    or not data["model"]
                    or len(data["choices"]) != 1
                    or data["choices"][0].get("finish_reason") != "stop"
                ):
                    raise ValueError("Missing completion identity or successful termination")
                usage = data["usage"]
                if not isinstance(usage, dict):
                    raise ValueError("Invalid usage object")
                if any(
                    type(usage.get(k)) is not int or usage[k] < 0
                    for k in ("prompt_tokens", "completion_tokens", "total_tokens")
                ):
                    raise ValueError("Missing usage")
            content = data["choices"][0]["message"]["content"]
            output = output_schema.model_validate_json(content)
            usage_data = data.get("usage") or {}
            if not isinstance(usage_data, dict):
                raise TypeError("Invalid usage")
        except (KeyError, IndexError, TypeError, ValueError, ValidationError) as exc:
            raise AIProviderSchemaError("OpenAI response did not match the structured schema") from exc

        return StructuredGenerateResult(
            output=output,
            usage=AIUsage(
                input_tokens=usage_data.get("prompt_tokens"),
                output_tokens=usage_data.get("completion_tokens"),
                total_tokens=usage_data.get("total_tokens"),
            ),
        )


_DIAGNOSTIC_TYPES = {
    kind: kind.__name__
    for kind in (
        HTTPError,
        URLError,
        OSError,
        socket.gaierror,
        socket.herror,
        TimeoutError,
        ConnectionError,
        ConnectionRefusedError,
        ConnectionResetError,
        ConnectionAbortedError,
        BrokenPipeError,
        ssl.SSLError,
        ssl.SSLCertVerificationError,
        str,
    )
}
_REQUEST_ID = re.compile(r"req_[A-Za-z0-9]{1,124}")


def safe_error_diagnostics(exc: Exception, *, api_key: str) -> dict:
    """Allowlisted scalar fields only; never stringify exceptions or copy headers."""
    data = {}
    if type(exc) in _DIAGNOSTIC_TYPES:
        data["exception_type"] = _DIAGNOSTIC_TYPES[type(exc)]
    detail = exc
    if isinstance(exc, HTTPError):
        if type(exc.code) is int and 100 <= exc.code <= 599:
            data["http_status"] = exc.code
        headers = exc.headers
        if headers is not None:
            ids = headers.get_all("x-request-id", []) if hasattr(headers, "get_all") else [headers.get("x-request-id")]
            if len(ids) == 1:
                request_id = ids[0]
                if (
                    type(request_id) is str
                    and len(request_id) <= 128
                    and _REQUEST_ID.fullmatch(request_id)
                    and (not api_key or api_key not in request_id)
                ):
                    data["request_id"] = request_id
    elif isinstance(exc, URLError):
        detail = exc.reason
        if type(detail) in _DIAGNOSTIC_TYPES:
            data["reason_type"] = _DIAGNOSTIC_TYPES[type(detail)]
    if isinstance(detail, OSError) and type(detail.errno) is int:
        data["errno"] = detail.errno
    if isinstance(detail, ssl.SSLCertVerificationError):
        verify_code = getattr(detail, "verify_code", None)
        if type(verify_code) is int:
            data["verify_code"] = verify_code
    return data


def strict_output_schema(schema: dict) -> dict:
    """Keep nullable fields while requiring their presence in strict provider output."""

    def visit(node):
        if isinstance(node, dict):
            node.pop("default", None)
            if node.get("type") == "object":
                node["required"] = list(node.get("properties", {}))
                node["additionalProperties"] = False
            for child in node.values():
                visit(child)
        elif isinstance(node, list):
            for child in node:
                visit(child)

    visit(schema)
    return schema
