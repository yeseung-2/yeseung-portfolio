"""Visitor chat questions stored as ``ChatQuery`` nodes for the Studio.

A ChatQuery has no relation, chunk, or embedding, so retrieval and the public
graph never read it. Contact details are masked and no client address is kept.
Writing is best effort: a failure here never blocks a chat answer.
"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from app.ingestion.pii import mask_pii

logger = logging.getLogger(__name__)

PAGE_SIZE = 50
_FIELDS = ("id", "question", "status", "citations", "request_id", "created_at")
_RETURN = "RETURN " + ", ".join(f"q.{name} AS {name}" for name in _FIELDS)

CREATE_CHAT_QUERY = """
// chat-query-create
CREATE (q:ChatQuery)
SET q = $properties
"""
LIST_CHAT_QUERIES = f"""
// chat-query-list
MATCH (q:ChatQuery)
WHERE $status IS NULL OR q.status = $status
WITH q ORDER BY q.created_at DESC, q.id
SKIP $skip LIMIT $limit
{_RETURN}
"""
COUNT_CHAT_QUERIES = """
// chat-query-count
MATCH (q:ChatQuery)
RETURN q.status AS status, count(*) AS total
"""
# created_at is a fixed-width UTC ISO-8601 string, so text order is time order.
DELETE_EXPIRED_CHAT_QUERIES = """
// chat-query-delete-expired
MATCH (q:ChatQuery) WHERE q.created_at < $cutoff
WITH q LIMIT 1000
DELETE q
RETURN count(*) AS total
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def record_chat_query(
    manager: Any,
    *,
    question: str,
    status: str,
    citations: list[str] | None = None,
    request_id: str | None = None,
) -> None:
    if manager is None or getattr(manager, "is_connected", True) is False:
        return
    properties = {
        "id": f"CQ-{secrets.token_hex(8).upper()}",
        "question": mask_pii(question.strip()),
        "status": status,
        "citations": list(citations or []),
        "request_id": request_id,
        "created_at": _now().isoformat(timespec="seconds"),
    }
    try:
        with manager.session() as session:
            session.run(CREATE_CHAT_QUERY, {"properties": properties}).consume()
    except Exception as exc:  # noqa: BLE001 - logging must never break chat
        logger.warning("chat query not recorded: %s", type(exc).__name__)


def list_chat_queries(manager: Any, *, status: str | None, skip: int, retention_days: int) -> dict[str, Any]:
    cutoff = (_now() - timedelta(days=retention_days)).isoformat(timespec="seconds")
    with manager.session() as session:
        session.run(DELETE_EXPIRED_CHAT_QUERIES, {"cutoff": cutoff}).consume()
        rows = session.run(LIST_CHAT_QUERIES, {"status": status, "skip": skip, "limit": PAGE_SIZE}).data()
        counts = {row["status"]: row["total"] for row in session.run(COUNT_CHAT_QUERIES, {}).data()}
    return {"queries": rows, "counts": counts, "page_size": PAGE_SIZE, "retention_days": retention_days}
