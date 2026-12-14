from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse, Response

from app.api.admin import router as admin_router
from app.api.chat import router as chat_router
from app.api.inquiries import router as inquiries_router
from app.api.local_review import router as local_review_router
from app.api.public_content import router as public_content_router
from app.config import get_settings
from app.database import (
    Neo4jAuthenticationError,
    Neo4jConfigurationError,
    Neo4jConnectionError,
    Neo4jManager,
    create_neo4j_manager,
)
from app.knowledge.neo4j_persistent import bind_source_driver
from app.knowledge.source_store import SourceStorageError
from app.rate_limit import EDGE_CLIENT_SCOPE, edge_client, edge_secret_matches

logger = logging.getLogger(__name__)


def _preload_embedding() -> None:
    try:
        from app.embedding import encode_texts

        encode_texts(["warmup"])
        logger.warning("Embedding model ready")
    except Exception as exc:
        logger.error("Embedding preload failed: %s", type(exc).__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    neo4j_manager = create_neo4j_manager(settings)
    app.state.neo4j = neo4j_manager

    if neo4j_manager is not None:
        try:
            neo4j_manager.connect()
            logger.info("Neo4j connected")
        except (
            Neo4jConfigurationError,
            Neo4jAuthenticationError,
            Neo4jConnectionError,
        ) as exc:
            logger.warning("Neo4j startup connection skipped: %s", type(exc).__name__)
    if neo4j_manager is not None and neo4j_manager.is_connected:
        bind_source_driver(neo4j_manager)
    else:
        bind_source_driver(None)

    if settings.embedding_preload:
        threading.Thread(target=_preload_embedding, name="embedding-preload", daemon=True).start()

    yield

    bind_source_driver(None)
    manager: Neo4jManager | None = getattr(app.state, "neo4j", None)
    if manager is not None:
        manager.close()


settings = get_settings()

app = FastAPI(title=settings.app_name, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat_router)
app.include_router(local_review_router)
app.include_router(public_content_router)
app.include_router(admin_router)
app.include_router(inquiries_router)

_LOOPBACK_ORIGINS = {"http://127.0.0.1:3000", "http://localhost:3000"}


@app.middleware("http")
async def local_admin_loopback_cors(request: Request, call_next):
    origin = request.headers.get("origin")
    allowed = origin in _LOOPBACK_ORIGINS and (
        request.url.path.startswith("/local-admin")
        or request.url.path.startswith("/api/v1/public")
        or request.url.path.startswith("/api/v1/admin")
    )
    if request.method == "OPTIONS" and allowed:
        return Response(
            status_code=204,
            headers={
                "Access-Control-Allow-Origin": origin or "",
                "Access-Control-Allow-Methods": "GET,PUT,POST,OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type",
                "Vary": "Origin",
            },
        )
    response = await call_next(request)
    if allowed and origin:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
    return response


@app.middleware("http")
async def edge_gate(request: Request, call_next):
    """Outermost layer. Refuses traffic that did not pass through the Worker."""
    secret = get_settings().edge_proxy_secret
    if secret and request.url.path != "/health":
        if not edge_secret_matches(request, secret):
            return JSONResponse(status_code=403, content={"detail": "edge_auth_required"})
        request.scope[EDGE_CLIENT_SCOPE] = edge_client(request)
    return await call_next(request)


@app.exception_handler(SourceStorageError)
def source_storage_error(_request: Request, exc: SourceStorageError) -> JSONResponse:
    """Reads that lose the database answer 503 instead of an unhandled error."""
    status = 503 if exc.code == "neo4j_unavailable" else 500
    return JSONResponse(status_code=status, content={"detail": exc.code})


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": settings.app_name}