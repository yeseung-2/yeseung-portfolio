"""Read-only query guard for Neo4j inventory and backup reads."""

from __future__ import annotations

import re
from typing import Any

from app.knowledge.errors import ReadOnlyQueryError

_WRITE = re.compile(
    r"\b(CREATE|MERGE|SET|DELETE|DETACH|REMOVE|DROP|FOREACH|INSERT|LOAD\s+CSV)\b",
    re.IGNORECASE,
)


def assert_readonly(query: str) -> None:
    if not query or not query.strip():
        raise ReadOnlyQueryError("empty_query")
    if ";" in query:
        raise ReadOnlyQueryError("multiple_statements")
    if _WRITE.search(query):
        raise ReadOnlyQueryError("write_query_refused")


def run_read(session, query: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Run one query in a read transaction. Write keywords are refused first."""
    assert_readonly(query)
    bound = params or {}

    def _work(tx):
        return [dict(record) for record in tx.run(query, bound)]

    execute_read = getattr(session, "execute_read", None)
    if execute_read is None:
        raise ReadOnlyQueryError("execute_read_required")
    return execute_read(_work)
