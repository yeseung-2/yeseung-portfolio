import os

import pytest

from app.config import Settings
from app.llm.exceptions import UnsupportedConfigurationError, UnsupportedProviderError
from app.llm.factory import create_llm_provider, create_llm_provider_for
from app.llm.providers import GeminiProvider, GroqProvider, OpenAIProvider


def test_create_gemini_provider():
    settings = Settings(
        _env_file=None,
        llm_provider="gemini",
        gemini_api_key="test-key",
    )
    provider = create_llm_provider(settings)
    assert isinstance(provider, GeminiProvider)
    assert provider.provider_id == "gemini"


def test_create_openai_provider():
    settings = Settings(
        _env_file=None,
        llm_provider="openai",
        openai_api_key="test-key",
    )
    provider = create_llm_provider(settings)
    assert isinstance(provider, OpenAIProvider)


def test_unsupported_provider():
    settings = Settings(_env_file=None, llm_provider="unknown", gemini_api_key="x")
    with pytest.raises(UnsupportedProviderError):
        create_llm_provider(settings)


def test_missing_provider_env(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    settings = Settings(_env_file=None)
    with pytest.raises(UnsupportedConfigurationError):
        create_llm_provider(settings)


def test_create_provider_by_name_without_llm_provider_env():
    settings = Settings(_env_file=None, gemini_api_key="test-key", llm_provider=None)
    provider = create_llm_provider_for(settings, "gemini")
    assert isinstance(provider, GeminiProvider)


def test_factory_ignores_llm_model_for_creation():
    settings = Settings(
        _env_file=None,
        llm_provider="groq",
        groq_api_key="k",
        llm_model=None,
    )
    provider = create_llm_provider(settings)
    assert isinstance(provider, GroqProvider)