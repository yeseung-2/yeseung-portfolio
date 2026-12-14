"""Visitor inquiries stored as ``Inquiry`` nodes.

An inquiry has no relation, chunk, or embedding, so retrieval, the public
graph, and the knowledge source never read it. There is no memory store: a
missing database is an error. The lookup token is returned once and only its
SHA-256 hash is stored.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from neo4j.exceptions import ConstraintError, DriverError, Neo4jError, TransientError

from app.knowledge import neo4j_persistent

STATUSES = ("open", "in_progress", "answered", "closed")
VISIBLE_STATUSES = frozenset({"answered", "closed"})
CONSENT_VERSION = "2026-12-14"
PAGE_SIZE = 50

_FIELDS = (
    "id", "content", "ai_status", "status", "answer", "answered_at",
    "created_at", "updated_at", "consent_at", "consent_version", "version",
)
_RETURN = "RETURN " + ", ".join(f"i.{name} AS {name}" for name in _FIELDS)

CREATE_INQUIRY = """
// inquiry-create
CREATE (i:Inquiry)
SET i = $properties
RETURN i.id AS id
"""
GET_INQUIRY = f"""
// inquiry-get
MATCH (i:Inquiry {{id: $id}})
{_RETURN}, i.token_hash AS token_hash
"""
LIST_INQUIRIES = f"""
// inquiry-list
MATCH (i:Inquiry)
WHERE $status IS NULL OR i.status = $status
WITH i ORDER BY i.created_at DESC, i.id
SKIP $skip LIMIT $limit
{_RETURN}
"""
COUNT_INQUIRIES = """
// inquiry-count
MATCH (i:Inquiry)
RETURN i.status AS status, count(*) AS total
"""
# The write takes the node lock before the version is compared.
UPDATE_INQUIRY = f"""
// inquiry-update
MATCH (i:Inquiry {{id: $id}})
SET i.lock = $updated_at
WITH i WHERE i.version = $version
SET i.status = $status, i.answer = $answer, i.answered_at = $answered_at,
    i.updated_at = $updated_at, i.version = i.version + 1
{_RETURN}
"""

DELETE_INQUIRY = """
// inquiry-delete
MATCH (i:Inquiry {id: $id})
WITH i, i.id AS id
DELETE i
RETURN id
"""
# created_at is a UTC ISO-8601 string with a fixed width, so text order is time order.
COUNT_EXPIRED = """
// inquiry-count-expired
MATCH (i:Inquiry) WHERE i.created_at < $cutoff
RETURN count(i) AS total
"""
DELETE_EXPIRED = """
// inquiry-delete-expired
MATCH (i:Inquiry) WHERE i.created_at < $cutoff
WITH i, i.id AS id
DELETE i
RETURN count(id) AS total
"""


class InquiryError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _cutoff(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


class InquiryStore:
    def __init__(self, manager: Any) -> None:
        self._manager = manager

    def _run(self, work: Callable[[Any], Any]) -> Any:
        from app.database import Neo4jConnectionError

        try:
            with self._manager.session() as session, session.begin_transaction() as tx:
                value = work(tx)
                tx.commit()
                return value
        except (ConstraintError, TransientError) as exc:
            raise InquiryError("version_conflict") from exc
        except (DriverError, Neo4jError, Neo4jConnectionError) as exc:
            raise InquiryError("neo4j_unavailable") from exc

    def create(self, content: str, ai_status: str | None) -> tuple[str, str]:
        """Return ``(inquiry_id, token)``. The token cannot be read again."""
        inquiry_id = f"INQ-{secrets.token_hex(8).upper()}"
        token = secrets.token_urlsafe(32)
        now = _now()
        properties = {
            "id": inquiry_id,
            "token_hash": hash_token(token),
            "content": content,
            "ai_status": ai_status,
            "status": "open",
            "answer": "",
            "answered_at": None,
            "created_at": now,
            "updated_at": now,
            "consent_at": now,
            "consent_version": CONSENT_VERSION,
            "version": 1,
        }
        self._run(lambda tx: tx.run(CREATE_INQUIRY, {"properties": properties}).data())
        return inquiry_id, token

    def lookup(self, inquiry_id: str, token: str) -> dict[str, Any] | None:
        """Visitor view. A wrong token and an unknown id are the same result."""
        row = self._one(inquiry_id)
        stored = str(row["token_hash"]) if row else hash_token("")
        if not hmac.compare_digest(stored, hash_token(token)) or row is None:
            return None
        visible = row["status"] in VISIBLE_STATUSES and bool(row["answer"])
        return {
            "id": row["id"],
            "content": row["content"],
            "status": row["status"],
            "created_at": row["created_at"],
            "answer": row["answer"] if visible else None,
            "answered_at": row["answered_at"] if visible else None,
        }

    def get(self, inquiry_id: str) -> dict[str, Any] | None:
        row = self._one(inquiry_id)
        return None if row is None else {name: row[name] for name in _FIELDS}

    def list(self, status: str | None, skip: int) -> dict[str, Any]:
        def work(tx: Any) -> dict[str, Any]:
            rows = tx.run(LIST_INQUIRIES, {"status": status, "skip": skip, "limit": PAGE_SIZE}).data()
            counts = {row["status"]: row["total"] for row in tx.run(COUNT_INQUIRIES, {}).data()}
            return {"inquiries": rows, "counts": counts}

        return self._run(work)

    def update(self, inquiry_id: str, *, status: str, answer: str, version: int) -> dict[str, Any] | None:
        if status == "answered" and not answer:
            raise InquiryError("answer_required")

        def work(tx: Any) -> dict[str, Any] | None:
            rows = tx.run(GET_INQUIRY, {"id": inquiry_id}).data()
            if not rows:
                return None
            now = _now()
            answered_at = rows[0]["answered_at"]
            if status in VISIBLE_STATUSES and answer:
                if answered_at is None or answer != rows[0]["answer"]:
                    answered_at = now
            else:
                answered_at = None
            saved = tx.run(
                UPDATE_INQUIRY,
                {
                    "id": inquiry_id,
                    "version": version,
                    "status": status,
                    "answer": answer,
                    "answered_at": answered_at,
                    "updated_at": now,
                },
            ).data()
            if not saved:
                raise InquiryError("version_conflict")
            return saved[0]

        return self._run(work)

    def delete(self, inquiry_id: str) -> bool:
        return bool(self._run(lambda tx: tx.run(DELETE_INQUIRY, {"id": inquiry_id}).data()))

    def count_expired(self, days: int) -> int:
        return self._run(lambda tx: tx.run(COUNT_EXPIRED, {"cutoff": _cutoff(days)}).data())[0]["total"]

    def delete_expired(self, days: int) -> int:
        return self._run(lambda tx: tx.run(DELETE_EXPIRED, {"cutoff": _cutoff(days)}).data())[0]["total"]

    def _one(self, inquiry_id: str) -> dict[str, Any] | None:
        rows = self._run(lambda tx: tx.run(GET_INQUIRY, {"id": inquiry_id}).data())
        return rows[0] if rows else None


def open_inquiry_store() -> InquiryStore:
    """Return the Neo4j store or fail. Pytest cannot reach the live driver."""
    if os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("KNOWLEDGE_NEO4J_TEST_DOUBLE") != "1":
        raise InquiryError("neo4j_unavailable")
    manager = neo4j_persistent._driver
    if manager is None or getattr(manager, "is_connected", True) is False:
        raise InquiryError("neo4j_unavailable")
    return InquiryStore(manager)


class RequestLimiter:
    """Sliding window per client plus one total. Counts live in this process."""

    def __init__(self, *, per_client: int, total: int, window_seconds: int) -> None:
        self.per_client = per_client
        self.total = total
        self.window = window_seconds
        self._events: deque[tuple[float, str]] = deque()
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self._events.clear()

    def allow(self, client: str) -> bool:
        now = time.monotonic()
        with self._lock:
            while self._events and self._events[0][0] <= now - self.window:
                self._events.popleft()
            if len(self._events) >= self.total:
                return False
            if sum(1 for _at, host in self._events if host == client) >= self.per_client:
                return False
            self._events.append((now, client))
            return True


create_limiter = RequestLimiter(per_client=5, total=60, window_seconds=60 * 60)
lookup_limiter = RequestLimiter(per_client=30, total=600, window_seconds=10 * 60)
