"""Read-only operational inventory and a confirmed backup wrapper.

Counts, labels, constraints, indexes, and hash fingerprints only.
The inventory does not return document bodies or embeddings.
``prepare_operational_backup`` is a separate confirmed export.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from app.knowledge.cypher_guard import run_read
from app.knowledge.errors import MigrationApplyDisabled
from app.knowledge.hashing import sha256_text
from app.knowledge.legacy import assert_manifest_destination

_LABELS = "CALL db.labels() YIELD label RETURN label ORDER BY label"
_COUNTS = """
MATCH (n)
RETURN labels(n) AS labels, count(n) AS count
"""
_NOTES = "MATCH (n:Note) RETURN count(n) AS count"
_CHUNKS = "MATCH (c:Chunk) RETURN count(c) AS count"
_SEMANTIC = """
MATCH (a:Note)-[r]->(b:Note)
WHERE type(r) <> 'HAS_CHUNK'
RETURN count(r) AS count
"""
_FINGERPRINT = """
MATCH (n:Note)
RETURN n.id AS id
ORDER BY n.id
"""
_CHUNK_FINGERPRINT = """
MATCH (c:Chunk)
RETURN c.id AS id, c.embedding_model AS embedding_model, c.embedding_revision AS embedding_revision
ORDER BY c.id
"""
_CONSTRAINTS = """
SHOW CONSTRAINTS YIELD name, type
RETURN name, type
ORDER BY name
"""
_INDEXES = """
SHOW INDEXES YIELD name, type, state
RETURN name, type, state
ORDER BY name
"""


def _count(session, query: str) -> int | None:
    try:
        rows = run_read(session, query)
    except Exception:
        return None
    if not rows:
        return 0
    value = rows[0].get("count")
    return int(value) if value is not None else 0


def read_operational_inventory(session) -> dict[str, object]:
    """Labels, schema, counts, and a note-hash fingerprint. No bodies."""
    labels = sorted(row.get("label") for row in run_read(session, _LABELS) if row.get("label"))
    grouped = []
    for row in run_read(session, _COUNTS):
        grouped.append({"labels": list(row.get("labels") or []), "count": int(row.get("count") or 0)})
    fingerprint_rows = run_read(session, _FINGERPRINT)
    encoded = json.dumps(
        [{"id": row.get("id")} for row in fingerprint_rows],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    chunk_rows = run_read(session, _CHUNK_FINGERPRINT)
    chunk_encoded = json.dumps(
        [
            {
                "id": row.get("id"),
                "embedding_model": row.get("embedding_model"),
                "embedding_revision": row.get("embedding_revision"),
            }
            for row in chunk_rows
        ],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    constraints = run_read(session, _CONSTRAINTS)
    indexes = run_read(session, _INDEXES)
    return {
        "labels": labels,
        "label_counts": grouped,
        "note_count": _count(session, _NOTES),
        "chunk_count": _count(session, _CHUNKS),
        "semantic_relation_count": _count(session, _SEMANTIC),
        "note_fingerprint": sha256_text("neo4j-note-id-v1\n" + encoded),
        "chunk_fingerprint": sha256_text("neo4j-chunk-revision-v1\n" + chunk_encoded),
        "constraint_names": [row.get("name") for row in constraints],
        "index_names": [row.get("name") for row in indexes],
        "writes_executed": 0,
    }


def prepare_operational_backup(session, dest: Path, *, confirm: bool = False):
    """Write a recovery backup with owner-only permissions.

    Refuses evaluation snapshot names. Does nothing unless ``confirm`` is true.
    """

    from app.knowledge.backup import export_backup
    from app.knowledge.filesec import PRIVATE_FILE_MODE

    if not confirm:
        raise MigrationApplyDisabled("backup_export_not_confirmed")
    assert_manifest_destination(dest)
    if "evaluation" in dest.name:
        raise MigrationApplyDisabled("evaluation_snapshot_overwrite_refused")
    manifest = export_backup(session, dest, confirm_backup=True, purpose="pre_migration")
    os.chmod(dest, PRIVATE_FILE_MODE)
    sidecar = dest.with_suffix(".manifest.json")
    if sidecar.is_file():
        os.chmod(sidecar, PRIVATE_FILE_MODE)
    return manifest
