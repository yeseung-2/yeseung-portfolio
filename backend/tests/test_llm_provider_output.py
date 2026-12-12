from unittest.mock import MagicMock

import pytest

from app.llm.providers.openai import OpenAIProvider
from app.llm.schemas import GenerateInput, GenerateOutput
from app.config import Settings


def test_generate_output_schema():
    output = GenerateOutput(
        text="hello",
        provider="openai",
        model="gpt-4o-mini",
        latency_ms=12.5,
        input_tokens=None,
        output_tokens=None,
        finish_reason="stop",
    )
    assert output.input_tokens is None
    assert output.provider == "openai"


def test_openai_generate_maps_response(monkeypatch):
    settings = Settings(openai_api_key="test", _env_file=None)

    choice = MagicMock()
    choice.message.content = "CONNECTION_OK"
    choice.finish_reason = "stop"

    usage = MagicMock()
    usage.prompt_tokens = 4
    usage.completion_tokens = 2

    response = MagicMock()
    response.choices = [choice]
    response.usage = usage
    response.model = "gpt-4o-mini"

    client = MagicMock()
    client.chat.completions.create.return_value = response

    provider = OpenAIProvider(settings)
    monkeypatch.setattr(provider, "_client", client)

    result = provider.generate(
        GenerateInput(
            system_prompt="sys",
            user_prompt="Reply with exactly: CONNECTION_OK",
            model_id="gpt-4o-mini",
        )
    )

    assert result.text == "CONNECTION_OK"
    assert result.input_tokens == 4
    assert result.output_tokens == 2
    assert result.provider == "openai"