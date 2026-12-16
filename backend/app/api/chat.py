from __future__ import annotations

import os

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

from app.chat_log import record_chat_query
from app.config import get_settings
from app.database import Neo4jConnectionError
from app.embedding import encode_texts
from app.ingestion.publication_policy import PublicationPolicyError, load_publication_policy
from app.llm.exceptions import LLMError, UnsupportedConfigurationError
from app.llm.factory import create_llm_provider
from app.rag.service import GenerationServiceError, RetrievalServiceError, answer_with_retrieval
from app.rate_limit import chat_limiter, client_host
from app.retrieval.neo4j_store import Neo4jRetrievalStore
from app.retrieval.operational import operational_retrieval_policy

router = APIRouter()


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class ChatResponse(BaseModel):
    request_id: str
    status: str
    answer: str
    citations: list[str]


@router.post("/api/v1/chat", response_model=ChatResponse)
def chat(
    body: ChatRequest,
    request: Request,
    x_admin_trace: str | None = Header(default=None),
) -> dict:
    settings = get_settings()
    retry_after = chat_limiter.check(
        client_host(request),
        [(60, settings.chat_rate_limit_per_minute), (3600, settings.chat_rate_limit_per_hour)],
    )
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail={"error": "too_many_requests"},
            headers={"Retry-After": str(retry_after)},
        )
    manager = getattr(request.app.state, "neo4j", None)
    if manager is None or not manager.is_connected:
        raise HTTPException(status_code=503, detail={"error": "retrieval_unavailable"})
    if not settings.llm_provider or not settings.llm_model:
        raise HTTPException(status_code=503, detail={"error": "generation_not_configured"})

    include_trace = bool(
        settings.admin_trace_token
        and x_admin_trace
        and x_admin_trace == settings.admin_trace_token
    )
    try:
        provider = create_llm_provider(
            settings.model_copy(update={"llm_timeout_seconds": settings.chat_llm_timeout_seconds})
        )
    except UnsupportedConfigurationError as exc:
        raise HTTPException(status_code=503, detail={"error": "generation_not_configured"}) from exc

    # A configured path that is missing refuses the chat. Without this, the
    # loader would fall back to a policy with no approved categories.
    try:
        base_policy = load_publication_policy(os.environ.get("KNOWLEDGE_POLICY_PATH") or None)
    except PublicationPolicyError as exc:
        raise HTTPException(status_code=503, detail={"error": "retrieval_unavailable"}) from exc
    policy = operational_retrieval_policy(base_policy)

    def embed_query(text: str):
        return encode_texts([text])[0]

    try:
        with manager.session() as session:
            store = Neo4jRetrievalStore(session, operational=True)
            payload = answer_with_retrieval(
                question=body.question,
                store=store,
                embed_query=embed_query,
                provider=provider,
                model_id=settings.llm_model,
                policy=policy,
                include_trace=include_trace,
            )
    except RetrievalServiceError as exc:
        record_chat_query(manager, question=body.question, status="error")
        raise HTTPException(
            status_code=503, detail={"error": "retrieval_failed", "error_type": str(exc)}
        ) from exc
    except (GenerationServiceError, LLMError) as exc:
        record_chat_query(manager, question=body.question, status="error")
        raise HTTPException(
            status_code=502, detail={"error": "generation_failed", "error_type": type(exc).__name__}
        ) from exc
    except Neo4jConnectionError as exc:
        raise HTTPException(status_code=503, detail={"error": "retrieval_unavailable"}) from exc

    record_chat_query(
        manager,
        question=body.question,
        status=str(payload.get("status") or "unknown"),
        citations=[str(c) for c in payload.get("citations") or []],
        request_id=payload.get("request_id"),
    )
    if not include_trace:
        payload.pop("retrieval_trace", None)
        payload.pop("validation", None)
    return payload
