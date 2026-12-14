"""Restore an offline store from a captured payload.

Live Neo4j restore stays disabled in ``backup.restore_backup``. This module
replaces the synthetic store contents and checks them against the payload.
It does not open a database.
"""

from __future__ import annotations

from typing import Any

from app.knowledge.apply_engine import OfflineStore
from app.knowledge.errors import MigrationApplyDisabled

_RESTORE_KEYS = (
    "notes",
    "chunks",
    "has_chunk",
    "semantic_relationships",
    "management_documents",
    "management_relations",
    "display",
    "schema",
)


def restore_offline(store: OfflineStore, payload: dict[str, Any], *, live_session: object | None = None) -> None:
    if live_session is not None:
        raise MigrationApplyDisabled("live_restore_disabled")
    missing = [key for key in _RESTORE_KEYS if key not in payload]
    if missing:
        raise MigrationApplyDisabled("restore_payload_incomplete")
    if payload.get("hash_only") is True:
        raise MigrationApplyDisabled("hash_only_backup_rejected")
    for chunk in (payload.get("chunks") or {}).values():
        if "embedding" not in chunk:
            raise MigrationApplyDisabled("chunk_embedding_missing")
    store.load_state(payload)


def verify_offline_restore(store: OfflineStore, payload: dict[str, Any]) -> list[str]:
    """Return mismatch codes. Empty means the restored store matches the payload."""
    current = store.export_state()
    mismatches: list[str] = []
    for key in _RESTORE_KEYS:
        if current.get(key) != payload.get(key):
            mismatches.append(key)
    return mismatches
