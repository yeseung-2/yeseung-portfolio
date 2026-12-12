from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

from app.config import get_settings
from app.database import Neo4jConnectionError
from app.embedding import encode_texts
from app.ingestion.publication_policy import load_publication_policy
from app.llm.exceptions import LLMError, UnsupportedConfigurationError
from app.llm.factory import create_llm_provider
from app.rag.service import GenerationServiceError, RetrievalServiceError, answer_with_retrieval
from app.retrieval.neo4j_store import Neo4jRetrievalStore

router = APIRouter()


class ChatRequest(BaseModel):
    question: str = Field(min_length=1)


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
        provider = create_llm_provider(settings)
    except UnsupportedConfigurationError as exc:
        raise HTTPException(status_code=503, detail={"error": "generation_not_configured"}) from exc

    policy = load_publication_policy(None)

    def embed_query(text: str):
        return encode_texts([text])[0]

    try:
        with manager.session() as session:
            store = Neo4jRetrievalStore(session)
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
        raise HTTPException(
            status_code=503, detail={"error": "retrieval_failed", "error_type": str(exc)}
        ) from exc
    except (GenerationServiceError, LLMError) as exc:
        raise HTTPException(
            status_code=502, detail={"error": "generation_failed", "error_type": type(exc).__name__}
        ) from exc
    except Neo4jConnectionError as exc:
        raise HTTPException(status_code=503, detail={"error": "retrieval_unavailable"}) from exc

    if not include_trace:
        payload.pop("retrieval_trace", None)
        payload.pop("validation", None)
    return payload
