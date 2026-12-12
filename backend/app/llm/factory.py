from __future__ import annotations

from app.config import Settings
from app.llm.base import BaseLLMProvider
from app.llm.exceptions import UnsupportedConfigurationError, UnsupportedProviderError
from app.llm.providers import GeminiProvider, GroqProvider, OpenAIProvider

_PROVIDERS: dict[str, type[BaseLLMProvider]] = {
    "gemini": GeminiProvider,
    "openai": OpenAIProvider,
    "groq": GroqProvider,
}


def create_llm_provider(settings: Settings) -> BaseLLMProvider:
    provider_name = (settings.llm_provider or "").strip().lower()
    if not provider_name:
        raise UnsupportedConfigurationError("LLM_PROVIDER is not set")

    provider_cls = _PROVIDERS.get(provider_name)
    if provider_cls is None:
        raise UnsupportedProviderError(f"Unsupported LLM provider: {provider_name}")

    return provider_cls(settings)


def create_llm_provider_optional(settings: Settings) -> BaseLLMProvider | None:
    if not settings.llm_provider:
        return None
    return create_llm_provider(settings)


def create_llm_provider_for(settings: Settings, provider_name: str) -> BaseLLMProvider:
    """Instantiate a provider by id (independent of settings.llm_provider)."""
    name = provider_name.strip().lower()
    provider_cls = _PROVIDERS.get(name)
    if provider_cls is None:
        raise UnsupportedProviderError(f"Unsupported LLM provider: {provider_name}")
    return provider_cls(settings)