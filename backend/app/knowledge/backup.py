"""Full-property backup and a disabled restore path.

A backup must include note properties, chunk properties and embeddings,
HAS_CHUNK edges, semantic relationships, constraints, and indexes. A
hash-only file is rejected. Live restore is disabled in this phase.
The evaluation snapshot file is never overwritten.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.knowledge.cypher_guard import run_read
from app.knowledge.errors import MigrationApplyDisabled
from app.knowledge.hashing import sha256_text
from app.knowledge.models import BackupManifest

PAYLOAD_KEYS = (
    "notes",
    "chunks",
    "has_chunk",
    "semantic_relationships",
    "constraints",
    "indexes",
    "management",
)

EVALUATION_SNAPSHOT_NAME = "evaluation-snapshot.json"
RESTORE_TOKEN = "restore-evaluation-snapshot"


def assert_backup_restorable(payload: dict[str, Any]) -> None:
    if payload.get("hash_only") is True:
        raise ValueError("hash_only_backup_rejected")
    for key in PAYLOAD_KEYS:
        if key not in payload:
            raise ValueError(f"backup_missing:{key}")
    notes = payload["notes"]
    chunks = payload["chunks"]
    if not isinstance(notes, list) or not isinstance(chunks, list):
        raise ValueError("backup_collections_must_be_lists")
    for note in notes:
        if not isinstance(note, dict) or "properties" not in note:
            raise ValueError("backup_note_properties_missing")
    for chunk in chunks:
        embedding = chunk.get("embedding") if isinstance(chunk, dict) else None
        if not isinstance(embedding, list) or not embedding:
            raise ValueError("backup_embedding_missing")
        if not isinstance(chunk.get("properties"), dict):
            raise ValueError("backup_chunk_properties_missing")


def manifest_from_payload(payload: dict[str, Any], *, purpose: str) -> BackupManifest:
    assert_backup_restorable(payload)
    encoded = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return BackupManifest(
        purpose=purpose,  # type: ignore[arg-type]
        note_count=len(payload["notes"]),
        chunk_count=len(payload["chunks"]),
        has_chunk_count=len(payload["has_chunk"]),
        semantic_relation_count=len(payload["semantic_relationships"]),
        constraint_count=len(payload["constraints"]),
        index_count=len(payload["indexes"]),
        payload_sha256=sha256_text(encoded.decode("utf-8")),
        payload_bytes=len(encoded),
        contains_embeddings=True,
        contains_note_properties=True,
    )


def verify_restore_counts(manifest: BackupManifest, observed: dict[str, int]) -> list[str]:
    """Read-only comparison of counts. Returns mismatched field names."""
    expected = {
        "notes": manifest.note_count,
        "chunks": manifest.chunk_count,
        "has_chunk": manifest.has_chunk_count,
        "semantic_relationships": manifest.semantic_relation_count,
        "constraints": manifest.constraint_count,
        "indexes": manifest.index_count,
    }
    return sorted(key for key, value in expected.items() if observed.get(key) != value)


def verify_restore_payload(manifest: BackupManifest, payload: dict[str, Any]) -> list[str]:
    """Confirm the payload is complete and matches the manifest hash."""
    assert_backup_restorable(payload)
    current = manifest_from_payload(payload, purpose=manifest.purpose)
    mismatches = []
    if current.payload_sha256 != manifest.payload_sha256:
        mismatches.append("payload_sha256")
    if current.note_count != manifest.note_count:
        mismatches.append("note_count")
    if current.chunk_count != manifest.chunk_count:
        mismatches.append("chunk_count")
    return mismatches


def _read_properties(session, query: str) -> list[dict[str, Any]]:
    return run_read(session, query)


def read_backup_payload(session) -> dict[str, Any]:
    """Read full node and relationship properties. Caller must not print this."""
    notes = _read_properties(
        session,
        "MATCH (n:Note) RETURN n.id AS id, properties(n) AS properties ORDER BY n.id",
    )
    chunks = _read_properties(
        session,
        "MATCH (c:Chunk) RETURN c.id AS id, properties(c) AS properties ORDER BY c.id",
    )
    normalized_chunks = []
    for row in chunks:
        properties = dict(row.get("properties") or {})
        embedding = properties.get("embedding")
        if isinstance(embedding, list):
            vector = list(embedding)
        elif embedding is None:
            vector = None
        else:
            try:
                vector = [float(item) for item in embedding]
            except TypeError:
                vector = None
        normalized_chunks.append(
            {
                "id": row.get("id"),
                "properties": properties,
                "embedding": vector,
            }
        )
    has_chunk = _read_properties(
        session,
        """
        MATCH (n:Note)-[r:HAS_CHUNK]->(c:Chunk)
        RETURN n.id AS source_id, c.id AS target_id, properties(r) AS properties
        ORDER BY source_id, target_id
        """,
    )
    semantic = _read_properties(
        session,
        """
        MATCH (a:Note)-[r]->(b:Note)
        WHERE type(r) <> 'HAS_CHUNK'
        RETURN a.id AS source_id, type(r) AS relation_type, b.id AS target_id,
               properties(r) AS properties
        ORDER BY source_id, relation_type, target_id
        """,
    )
    constraints = _safe_admin(
        session,
        "SHOW CONSTRAINTS YIELD name, type, entityType, labelsOrTypes, properties "
        "RETURN name, type, entityType, labelsOrTypes, properties ORDER BY name",
    )
    indexes = _safe_admin(
        session,
        "SHOW INDEXES YIELD name, type, entityType, labelsOrTypes, properties, state "
        "RETURN name, type, entityType, labelsOrTypes, properties, state ORDER BY name",
    )
    management = _read_properties(
        session,
        """
        MATCH (n)
        WHERE n:KnowledgeDocument OR n:DocumentDraft OR n:DocumentRevision
           OR n:PortfolioProject OR n:PortfolioSettings OR n:DisplayContent
        RETURN labels(n) AS labels, properties(n) AS properties
        """,
    )
    return {
        "notes": notes,
        "chunks": normalized_chunks,
        "has_chunk": has_chunk,
        "semantic_relationships": semantic,
        "constraints": constraints,
        "indexes": indexes,
        "management": management,
        "hash_only": False,
    }


def _safe_admin(session, query: str) -> list[dict[str, Any]]:
    try:
        return run_read(session, query)
    except Exception as exc:
        return [{"read_error": type(exc).__name__}]


def export_backup(
    session,
    dest: Path,
    *,
    confirm_backup: bool = False,
    purpose: str = "pre_migration",
) -> BackupManifest:
    if not confirm_backup:
        raise MigrationApplyDisabled("backup_export_not_confirmed")
    if purpose == "evaluation_snapshot" and dest.exists():
        raise MigrationApplyDisabled("evaluation_snapshot_already_exists")
    payload = read_backup_payload(session)
    assert_backup_restorable(payload)
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(encoded)
    manifest = manifest_from_payload(payload, purpose=purpose)
    dest.with_suffix(".manifest.json").write_text(
        json.dumps(manifest.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return manifest


def restore_backup(
    _session,
    _src: Path,
    *,
    confirm_restore: bool = False,
    restore_token: str = "",
) -> None:
    """Restore is defined and disabled. Verification uses ``verify_restore_payload``."""
    if not confirm_restore or restore_token != RESTORE_TOKEN:
        raise MigrationApplyDisabled("restore_not_confirmed")
    raise MigrationApplyDisabled("live_restore_disabled")
