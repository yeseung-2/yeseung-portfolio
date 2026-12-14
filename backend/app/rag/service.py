from __future__ import annotations

import logging
import uuid

import numpy as np

from app.llm.base import BaseLLMProvider
from app.llm.exceptions import LLMError
from app.llm.schemas import GenerateInput, GenerationConfig
from app.rag.prompt import PRODUCTION_SYSTEM_PROMPT, build_user_prompt
from app.rag.validate import validate_model_output
from app.retrieval.config import RetrievalConfig
from app.retrieval.guard import REFUSAL_ANSWER, screen_question
from app.retrieval.models import RetrievalResult
from app.retrieval.operational import recheck_evidence
from app.retrieval.pipeline import retrieve
from app.retrieval.store import RetrievalStore

logger = logging.getLogger(__name__)

_GENERATION = GenerationConfig(temperature=0.0, max_output_tokens=1024, top_p=1.0)


class RetrievalServiceError(Exception):
    """Search path failed. Distinct from generation errors."""


class GenerationServiceError(Exception):
    """LLM path failed after retrieval."""


def answer_with_retrieval(
    *,
    question: str,
    store: RetrievalStore,
    embed_query,
    provider: BaseLLMProvider,
    model_id: str,
    policy: dict,
    config: RetrievalConfig | None = None,
    mode: str = "hybrid",
    include_trace: bool = False,
) -> dict:
    request_id = str(uuid.uuid4())
    cfg = config or RetrievalConfig()
    text = question.strip()
    if len(text) > cfg.max_question_chars:
        return _public(
            request_id=request_id,
            status="clarification_required",
            answer="질문이 너무 깁니다. 핵심만 짧게 다시 질문해 주세요.",
            citations=[],
        )

    reason = screen_question(text)
    if reason == "empty_question":
        return _public(
            request_id=request_id,
            status="clarification_required",
            answer="질문 내용을 입력해 주세요.",
            citations=[],
        )
    if reason in {"private_request", "prompt_injection"}:
        return _public(
            request_id=request_id,
            status="restricted",
            answer=REFUSAL_ANSWER,
            citations=[],
        )

    try:
        vector = np.asarray(embed_query(text), dtype=np.float64)
        retrieved: RetrievalResult = retrieve(
            store, vector, cfg, policy, mode=mode  # type: ignore[arg-type]
        )
        if policy.get("operational_managed_only"):
            retrieved.evidence = recheck_evidence(store, retrieved.evidence, policy)
    except Exception as exc:
        logger.warning("retrieval failed: %s", type(exc).__name__)
        raise RetrievalServiceError(type(exc).__name__) from exc

    if not retrieved.evidence:
        body = _public(
            request_id=request_id,
            status="insufficient_evidence",
            answer="공개 근거에서 이 질문을 뒷받침하는 내용을 찾지 못했습니다.",
            citations=[],
        )
        if include_trace:
            body["retrieval_trace"] = retrieved.trace.model_dump()
        return body

    user_prompt = build_user_prompt(text, retrieved.evidence, include_evidence=True)
    payload = GenerateInput(
        system_prompt=PRODUCTION_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        model_id=model_id,
        config=_GENERATION,
    )
    try:
        output = provider.generate(payload, retry_transient=False)
    except LLMError as exc:
        logger.warning("generation failed: %s", type(exc).__name__)
        raise GenerationServiceError(type(exc).__name__) from exc

    checked = validate_model_output(output.text, retrieved.evidence)
    body = _public(
        request_id=request_id,
        status=checked["status"],
        answer=checked["answer"],
        citations=list(checked["citations"]),
    )
    if include_trace:
        body["retrieval_trace"] = retrieved.trace.model_dump()
        body["validation"] = checked["validation"]
    return body


def _public(*, request_id: str, status: str, answer: str, citations: list[str]) -> dict:
    return {
        "request_id": request_id,
        "status": status,
        "answer": answer,
        "citations": citations,
    }
