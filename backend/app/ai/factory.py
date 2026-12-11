from app.ai.base import AIProvider, AIProviderConfigurationError
from app.ai.mock_provider import MockProvider
from app.ai.ollama_provider import OllamaProvider
from app.ai.openai_provider import OpenAIProvider
from app.core.config import Settings


def create_ai_provider(settings: Settings) -> AIProvider:
    if settings.ai_provider == "mock":
        return MockProvider()
    if settings.ai_provider == "openai":
        return OpenAIProvider(
            api_key=settings.openai_api_key,
            model_name=settings.openai_model,
            timeout_seconds=settings.ai_request_timeout_seconds,
        )
    if settings.ai_provider == "ollama":
        return OllamaProvider(
            base_url=settings.ollama_base_url,
            model_name=settings.ollama_model,
            timeout_seconds=settings.ai_request_timeout_seconds,
            generation_options={"num_predict": settings.ai_max_output_tokens},
        )
    raise AIProviderConfigurationError(f"Unknown AI_PROVIDER: {settings.ai_provider}")
