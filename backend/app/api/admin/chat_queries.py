"""Visitor questions sent to the portfolio AI."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from app.api.admin.deps import require_admin
from app.chat_log import list_chat_queries
from app.config import get_settings

router = APIRouter()


@router.get("/chat-queries")
def list_chat_queries_route(
    request: Request,
    status: str | None = Query(default=None, max_length=40),
    skip: int = Query(default=0, ge=0, le=100_000),
) -> dict:
    require_admin(request)
    manager = getattr(request.app.state, "neo4j", None)
    if manager is None or not manager.is_connected:
        raise HTTPException(status_code=503, detail="neo4j_unavailable")
    try:
        return list_chat_queries(
            manager, status=status, skip=skip, retention_days=get_settings().chat_query_retention_days
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail="neo4j_unavailable") from exc
