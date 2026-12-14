from __future__ import annotations

import time

import groq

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


class GroqProvider(BaseLLMProvider):
    def __init__(self, settings: Settings) -> None:
        if not settings.groq_api_key:
            raise UnsupportedConfigurationError("GROQ_API_KEY is not set")
        # A bounded request does not retry, so the bound covers the whole call.
        limits = (
            {"timeout": settings.llm_timeout_seconds, "max_retries": 0}
            if settings.llm_timeout_seconds
            else {}
        )
        self._client = groq.Groq(api_key=settings.groq_api_key, **limits)

    @property
    def provider_id(self) -> str:
        return "groq"

    def list_models(self) -> list[ModelInfo]:
        try:
            page = self._client.models.list()
            return [
                ModelInfo(model_id=m.id, display_name=m.id)
                for m in page.data
                if m.id
            ]
        except groq.GroqError as exc:
            raise _map_groq_error(exc) from exc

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
        except groq.GroqError as exc:
            raise _map_groq_error(exc) from exc

        latency_ms = (time.perf_counter() - started) * 1000
        if not response.choices:
            raise InvalidResponseError("Groq returned no choices")

        text = response.choices[0].message.content or ""
        if not text:
            raise InvalidResponseError("Groq returned empty text")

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


def _map_groq_error(exc: groq.GroqError) -> Exception:
    status = getattr(exc, "status_code", None)
    message = str(exc).lower()

    if status in (401, 403) or "api key" in message:
        return AuthenticationError("Groq authentication failed")
    if status == 404 or "not found" in message:
        return ModelNotFoundError("Groq model not found")
    if status == 429:
        if "quota" in message or "limit" in message and "rate" not in message:
            return InsufficientQuotaError("Groq quota exceeded")
        return RateLimitError("Groq rate limit exceeded")
    if status in (408, 504) or "timeout" in message:
        return TimeoutError("Groq request timed out")
    if status in (500, 502, 503) or "connection" in message:
        return ConnectionError("Groq connection failed")
    return InvalidResponseError("Groq returned an error response")