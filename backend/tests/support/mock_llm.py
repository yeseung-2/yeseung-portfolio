from __future__ import annotations

import time
from collections.abc import Callable

from app.llm.base import BaseLLMProvider
from app.llm.exceptions import ConnectionError
from app.llm.schemas import GenerateInput, GenerateOutput, ModelInfo


class MockLLMProvider(BaseLLMProvider):
    """Deterministic provider for offline tests. Does not open a network connection."""

    def __init__(
        self,
        provider_id: str = "mock",
        *,
        responses: dict[str, str] | None = None,
        responder: Callable[[GenerateInput], str] | None = None,
        fail_on: set[str] | None = None,
        listed_models: list[str] | None = None,
    ) -> None:
        self._provider_id = provider_id
        self._responses = responses or {}
        self._responder = responder
        self._fail_on = fail_on or set()
        self._listed_models = listed_models or ["mock-model"]

    @property
    def provider_id(self) -> str:
        return self._provider_id

    def list_models(self) -> list[ModelInfo]:
        return [ModelInfo(model_id=m, display_name=m) for m in self._listed_models]

    def _generate_once(self, payload: GenerateInput) -> GenerateOutput:
        if payload.model_id in self._fail_on:
            raise ConnectionError("mock API failure")

        if self._responder is not None:
            text = self._responder(payload)
        else:
            text = self._responses.get(payload.model_id) or self._responses.get(
                "__default__", ""
            )
            for key, value in self._responses.items():
                if key in payload.user_prompt:
                    text = value
                    break

        if not text and payload.model_id in self._fail_on:
            raise ConnectionError("mock failure")
        if text == "__RAISE__":
            raise ConnectionError("mock failure")

        started = time.perf_counter()
        latency_ms = (time.perf_counter() - started) * 1000
        return GenerateOutput(
            text=text,
            provider=self._provider_id,
            model=payload.model_id,
            latency_ms=round(latency_ms, 2),
            input_tokens=100,
            output_tokens=50,
            finish_reason="stop",
        )
