from unittest.mock import MagicMock

import openai
import pytest

from app.config import Settings
from app.llm.exceptions import AuthenticationError, InsufficientQuotaError, ModelNotFoundError, RateLimitError
from app.llm.providers.openai import OpenAIProvider, _map_openai_error
from app.llm.schemas import GenerateInput


def test_map_openai_authentication():
    exc = openai.AuthenticationError("bad key", response=MagicMock(), body=None)
    mapped = _map_openai_error(exc)
    assert isinstance(mapped, AuthenticationError)


def test_generate_does_not_retry_auth_error(monkeypatch):
    settings = Settings(openai_api_key="test", _env_file=None)
    provider = OpenAIProvider(settings)
    client = MagicMock()
    client.chat.completions.create.side_effect = openai.AuthenticationError(
        "bad",
        response=MagicMock(),
        body=None,
    )
    monkeypatch.setattr(provider, "_client", client)

    with pytest.raises(AuthenticationError):
        provider.generate(
            GenerateInput(
                system_prompt="s",
                user_prompt="u",
                model_id="gpt-4o-mini",
            )
        )
    assert client.chat.completions.create.call_count == 1


def test_generate_does_not_retry_insufficient_quota(monkeypatch):
    settings = Settings(openai_api_key="test", _env_file=None)
    provider = OpenAIProvider(settings)
    client = MagicMock()
    client.chat.completions.create.side_effect = openai.RateLimitError(
        "You exceeded your current quota",
        response=MagicMock(),
        body=None,
    )
    monkeypatch.setattr(provider, "_client", client)

    with pytest.raises(InsufficientQuotaError):
        provider.generate(
            GenerateInput(
                system_prompt="s",
                user_prompt="u",
                model_id="gpt-4o-mini",
            )
        )
    assert client.chat.completions.create.call_count == 1


def test_map_openai_not_found():
    exc = openai.NotFoundError("missing", response=MagicMock(), body=None)
    assert isinstance(_map_openai_error(exc), ModelNotFoundError)


def test_map_openai_rate_limit():
    exc = openai.RateLimitError("slow down", response=MagicMock(), body=None)
    assert isinstance(_map_openai_error(exc), RateLimitError)