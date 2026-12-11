"""In-process, single-use authorization for one exact evidence request. No global switch."""

from collections.abc import Callable
from threading import Lock
from urllib.request import Request

from app.ai.base import AIProviderConfigurationError
from app.ai.ollama_context import RuntimeIdentity, RuntimeTokenCheck
from app.ai.ollama_provider import OllamaProvider


class SingleUseOllamaCall:
    def __init__(
        self,
        *,
        expected_payload: bytes,
        verify_before_send: Callable[[bytes], tuple[RuntimeTokenCheck, RuntimeIdentity]],
        observer: Callable[[dict, bytes | None], None],
        authorization_id: str,
        expected_identity: RuntimeIdentity,
    ):
        self.expected_payload = expected_payload
        self.verify_before_send = verify_before_send
        self.observer = observer
        self.authorization_id = authorization_id
        self.expected_identity = expected_identity
        self.consumed = False
        self.runtime_check = None
        self.current_identity = None
        self._lock = Lock()

    def bind(self, provider: OllamaProvider) -> OllamaProvider:
        if type(provider) is not OllamaProvider or provider.request_guard is not None or provider.observer is not None:
            raise AIProviderConfigurationError("Single-use dispatch requires the original, unbound Ollama adapter")
        provider.request_guard = self.before_send
        provider.observer = self.observer
        return provider

    def before_send(self, request: Request) -> None:
        with self._lock:
            if self.consumed:
                raise AIProviderConfigurationError("Single-use authorization already consumed")
            # Consumed even on verification failure or timeout: never an implicit retry.
            self.consumed = True
        if (
            request.full_url != "http://127.0.0.1:11434/api/chat"
            or request.method != "POST"
            or request.data != self.expected_payload
        ):
            raise AIProviderConfigurationError("Request differs from the single authorized local request")
        try:
            check, identity = self.verify_before_send(request.data)
            expected = self.expected_identity.model_dump(exclude={"runner_pid", "runner_port"})
            current = identity.model_dump(exclude={"runner_pid", "runner_port"})
            if current != expected:
                raise ValueError("Model, template, runtime binary or context differs from the authorized baseline")
            if check.decision(request.data, identity) != "CONTEXT_FITS_GENERATION_DISABLED":
                raise ValueError("Fresh token context verification failed")
        except Exception as exc:
            raise AIProviderConfigurationError("Fresh single-use runtime verification failed") from exc
        self.runtime_check, self.current_identity = check, identity
