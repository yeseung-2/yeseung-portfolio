from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.chat import router as chat_router
from app.config import get_settings
from app.database import (
    Neo4jAuthenticationError,
    Neo4jConfigurationError,
    Neo4jConnectionError,
    Neo4jManager,
    create_neo4j_manager,
)

logger = logging.getLogger(__name__)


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

    yield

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


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": settings.app_name}