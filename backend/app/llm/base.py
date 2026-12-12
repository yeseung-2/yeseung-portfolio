from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod

from app.llm.exceptions import (
    ConnectionError,
    LLMError,
    RateLimitError,
    TimeoutError,
)
from app.llm.schemas import GenerateInput, GenerateOutput, ModelInfo

logger = logging.getLogger(__name__)

_RETRYABLE: tuple[type[LLMError], ...] = (ConnectionError, RateLimitError, TimeoutError)
_MAX_RETRIES = 2


class BaseLLMProvider(ABC):
    """Common interface for Gemini, OpenAI, and Groq adapters."""

    @property
    @abstractmethod
    def provider_id(self) -> str:
        ...

    @abstractmethod
    def list_models(self) -> list[ModelInfo]:
        ...

    def generate(self, payload: GenerateInput, *, retry_transient: bool = True) -> GenerateOutput:
        """Generate with optional limited retries for transient failures only."""
        if not retry_transient:
            return self._generate_once(payload)

        last_error: LLMError | None = None
        attempts = _MAX_RETRIES + 1

        for attempt in range(attempts):
            try:
                return self._generate_once(payload)
            except _RETRYABLE as exc:
                last_error = exc
                if attempt >= _MAX_RETRIES:
                    break
                logger.warning(
                    "%s transient error (attempt %s/%s): %s",
                    self.provider_id,
                    attempt + 1,
                    attempts,
                    type(exc).__name__,
                )
            except LLMError:
                raise

        assert last_error is not None
        raise last_error

    @abstractmethod
    def _generate_once(self, payload: GenerateInput) -> GenerateOutput:
        ...