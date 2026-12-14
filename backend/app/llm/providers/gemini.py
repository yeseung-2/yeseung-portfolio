from __future__ import annotations

import logging
import time

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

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

logger = logging.getLogger(__name__)


def normalize_gemini_model_id(model_id: str) -> str:
    return model_id.removeprefix("models/").strip()


class GeminiProvider(BaseLLMProvider):
    def __init__(self, settings: Settings) -> None:
        if not settings.gemini_api_key:
            raise UnsupportedConfigurationError("GEMINI_API_KEY is not set")
        self._settings = settings
        self._client = genai.Client(
            api_key=settings.gemini_api_key,
            http_options=(
                types.HttpOptions(timeout=int(settings.llm_timeout_seconds * 1000))
                if settings.llm_timeout_seconds
                else None
            ),
        )

    @property
    def provider_id(self) -> str:
        return "gemini"

    def list_models(self) -> list[ModelInfo]:
        try:
            models: list[ModelInfo] = []
            for item in self._client.models.list():
                model_id = getattr(item, "name", None) or getattr(item, "model", None)
                if not model_id:
                    continue
                models.append(
                    ModelInfo(
                        model_id=str(model_id).removeprefix("models/"),
                        display_name=getattr(item, "display_name", None),
                        description=getattr(item, "description", None),
                    )
                )
            return models
        except genai_errors.ClientError as exc:
            raise _map_gemini_error(exc) from exc
        except Exception as exc:
            raise ConnectionError("Gemini model list failed") from exc

    def _generate_once(self, payload: GenerateInput) -> GenerateOutput:
        config_kwargs: dict = {}
        if payload.system_prompt:
            config_kwargs["system_instruction"] = payload.system_prompt
        if payload.config:
            if payload.config.temperature is not None:
                config_kwargs["temperature"] = payload.config.temperature
            if payload.config.max_output_tokens is not None:
                config_kwargs["max_output_tokens"] = payload.config.max_output_tokens
            if payload.config.top_p is not None:
                config_kwargs["top_p"] = payload.config.top_p

        gen_config = types.GenerateContentConfig(**config_kwargs) if config_kwargs else None
        model_id = normalize_gemini_model_id(payload.model_id)

        started = time.perf_counter()
        try:
            response = self._client.models.generate_content(
                model=model_id,
                contents=payload.user_prompt,
                config=gen_config,
            )
        except genai_errors.ClientError as exc:
            raise _map_gemini_error(exc) from exc
        except TimeoutError as exc:
            raise TimeoutError("Gemini request timed out") from exc
        except Exception as exc:
            raise ConnectionError("Gemini generate failed") from exc

        latency_ms = (time.perf_counter() - started) * 1000
        text = getattr(response, "text", None)
        if not text:
            raise InvalidResponseError("Gemini returned empty text")

        usage = getattr(response, "usage_metadata", None)
        input_tokens = getattr(usage, "prompt_token_count", None) if usage else None
        output_tokens = getattr(usage, "candidates_token_count", None) if usage else None

        finish_reason = None
        candidates = getattr(response, "candidates", None) or []
        if candidates:
            finish_reason = getattr(candidates[0], "finish_reason", None)
            if finish_reason is not None:
                finish_reason = str(finish_reason)

        return GenerateOutput(
            text=text.strip(),
            provider=self.provider_id,
            model=model_id,
            latency_ms=round(latency_ms, 2),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            finish_reason=finish_reason,
        )


def _map_gemini_error(exc: genai_errors.ClientError) -> Exception:
    code = getattr(exc, "code", None)
    message = str(exc).lower()

    if code in (401, 403) or "api key" in message or "permission" in message:
        return AuthenticationError("Gemini authentication failed")
    if code == 404 or "not found" in message:
        return ModelNotFoundError("Gemini model not found")
    if code == 429 or "rate" in message:
        return RateLimitError("Gemini rate limit exceeded")
    if "quota" in message or "billing" in message:
        return InsufficientQuotaError("Gemini quota exceeded")
    if code in (408, 504) or "timeout" in message:
        return TimeoutError("Gemini request timed out")
    if code in (500, 502, 503):
        return ConnectionError("Gemini service unavailable")
    return InvalidResponseError("Gemini returned an error response")