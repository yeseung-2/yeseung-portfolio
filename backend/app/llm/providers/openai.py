from __future__ import annotations

import time

import openai

from app.config import Settings
from app.llm.base import BaseLLMProvider
from app.llm.exceptions import (
    AuthenticationError,
    ConnectionError,
    InsufficientQuotaError,
    InvalidResponseError,
    ModelNotFoundError,
    RateLimitError,
    TimeoutError,
    UnsupportedConfigurationError,
)
from app.llm.schemas import GenerateInput, GenerateOutput, ModelInfo


class OpenAIProvider(BaseLLMProvider):
    def __init__(self, settings: Settings) -> None:
        if not settings.openai_api_key:
            raise UnsupportedConfigurationError("OPENAI_API_KEY is not set")
        # A bounded request does not retry, so the bound covers the whole call.
        limits = (
            {"timeout": settings.llm_timeout_seconds, "max_retries": 0}
            if settings.llm_timeout_seconds
            else {}
        )
        self._client = openai.OpenAI(api_key=settings.openai_api_key, **limits)

    @property
    def provider_id(self) -> str:
        return "openai"

    def list_models(self) -> list[ModelInfo]:
        try:
            page = self._client.models.list()
            return [
                ModelInfo(model_id=m.id, display_name=m.id)
                for m in page.data
                if m.id
            ]
        except openai.OpenAIError as exc:
            raise _map_openai_error(exc) from exc

    def _generate_once(self, payload: GenerateInput) -> GenerateOutput:
        messages = [
            {"role": "system", "content": payload.system_prompt},
            {"role": "user", "content": payload.user_prompt},
        ]
        kwargs: dict = {
            "model": payload.model_id,
            "messages": messages,
        }
        if payload.config:
            if payload.config.temperature is not None:
                kwargs["temperature"] = payload.config.temperature
            if payload.config.max_output_tokens is not None:
                kwargs["max_tokens"] = payload.config.max_output_tokens
            if payload.config.top_p is not None:
                kwargs["top_p"] = payload.config.top_p

        started = time.perf_counter()
        try:
            response = self._client.chat.completions.create(**kwargs)
        except openai.OpenAIError as exc:
            raise _map_openai_error(exc) from exc

        latency_ms = (time.perf_counter() - started) * 1000
        if not response.choices:
            raise InvalidResponseError("OpenAI returned no choices")

        message = response.choices[0].message
        text = message.content or ""
        if not text:
            raise InvalidResponseError("OpenAI returned empty text")

        usage = response.usage
        return GenerateOutput(
            text=text.strip(),
            provider=self.provider_id,
            model=response.model or payload.model_id,
            latency_ms=round(latency_ms, 2),
            input_tokens=usage.prompt_tokens if usage else None,
            output_tokens=usage.completion_tokens if usage else None,
            finish_reason=response.choices[0].finish_reason,
        )


def _map_openai_error(exc: openai.OpenAIError) -> Exception:
    if isinstance(exc, openai.AuthenticationError):
        return AuthenticationError("OpenAI authentication failed")
    if isinstance(exc, openai.NotFoundError):
        return ModelNotFoundError("OpenAI model not found")
    if isinstance(exc, openai.RateLimitError):
        msg = str(exc).lower()
        if "quota" in msg or "billing" in msg or "insufficient" in msg:
            return InsufficientQuotaError("OpenAI quota exceeded")
        return RateLimitError("OpenAI rate limit exceeded")
    if isinstance(exc, openai.APITimeoutError):
        return TimeoutError("OpenAI request timed out")
    if isinstance(exc, (openai.APIConnectionError, openai.InternalServerError)):
        return ConnectionError("OpenAI connection failed")
    return InvalidResponseError("OpenAI returned an error response")