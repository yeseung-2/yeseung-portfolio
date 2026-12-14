"""Neo4j migration repository.

Schema statements run outside the data transaction. The data transaction
re-checks the note fingerprint and then merges only the planned ids. It does
not delete the graph. Live execution stays disabled unless ``permit_live``
is set, and this phase does not set that flag for the production database.
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.ingestion.schema_allowlist import ALLOWED_RELATION_TYPES
from app.knowledge.errors import KnowledgeMigrationError, MigrationApplyDisabled
from app.knowledge.hashing import sha256_text
from app.knowledge.sanitizer import restricted_line_codes
from app.knowledge.schema import management_schema_statements

_TYPE = re.compile(r"^[A-Z][A-Z0-9_]*$")

FINGERPRINT_QUERY = """
// knowledge-fingerprint
MATCH (n:Note)
RETURN n.id AS id, n.embedding_input_hash AS embedding_input_hash
ORDER BY n.id
"""

MERGE_DOCUMENT = """
// knowledge-merge-document
MERGE (d:KnowledgeDocument {id: $id})
SET d.type = $type,
    d.title = $title,
    d.retrieval_text = $retrieval_text,
    d.stored_body = $stored_body,
    d.body_redacted = $body_redacted,
    d.legacy_approval = $legacy_approval,
    d.admin_publication_approval = $admin_publication_approval,
    d.third_party = $third_party,
    d.embedding_model = $embedding_model,
    d.embedding_revision = $embedding_revision,
    d.embedding_dimension = $embedding_dimension,
    d.chunking_strategy = $chunking_strategy,
    d.embedding_input_hash = $embedding_input_hash
"""

MERGE_NOTE = """
// knowledge-merge-note
MERGE (n:Note {id: $id})
SET n.type = $type,
    n.title = $title,
    n.text = $text,
    n.embedding_model = $embedding_model,
    n.embedding_revision = $embedding_revision,
    n.embedding_input_hash = $embedding_input_hash
"""

DELETE_STALE_CHUNKS = """
// knowledge-delete-stale-chunks
MATCH (n:Note {id: $id})-[:HAS_CHUNK]->(c:Chunk)
WHERE c.id <> $keep_id
DETACH DELETE c
"""

MERGE_CHUNK = """
// knowledge-merge-chunk
MERGE (c:Chunk {id: $chunk_id})
SET c.note_id = $id,
    c.text = $text,
    c.embedding = $embedding,
    c.embedding_model = $embedding_model,
    c.embedding_revision = $embedding_revision,
    c.embedding_input_hash = $embedding_input_hash,
    c.index = 0
WITH c
MATCH (n:Note {id: $id})
MERGE (n)-[:HAS_CHUNK]->(c)
"""

REMOVE_SEARCH = """
// knowledge-remove-search
MATCH (n:Note {id: $id})
OPTIONAL MATCH (n)-[h:HAS_CHUNK]->(c:Chunk)
DELETE h
WITH n, collect(c) AS chunks
FOREACH (chunk IN chunks | DETACH DELETE chunk)
WITH DISTINCT n
DETACH DELETE n
"""

REMOVE_MANAGEMENT = """
// knowledge-remove-management
MATCH (d:KnowledgeDocument {id: $id})
DETACH DELETE d
"""

MERGE_DISPLAY = """
// knowledge-merge-display
MERGE (d:DisplayContent {id: $id})
SET d.kind = 'display_only',
    d.body = NULL
"""

DELETE_SEMANTIC = """
// knowledge-delete-semantic
MATCH (a:Note)-[r]->(b:Note)
WHERE type(r) <> 'HAS_CHUNK' AND a.id IN $scope AND b.id IN $scope
AND NOT (a.id + '|' + type(r) + '|' + b.id) IN $keep
DELETE r
"""

MERGE_MANAGEMENT_RELATION = """
// knowledge-merge-management-relation
MATCH (s:KnowledgeDocument {id: $source_id})
MATCH (t:KnowledgeDocument {id: $target_id})
MERGE (s)-[r:DOCUMENT_RELATION {relation_key: $relation_key}]->(t)
SET r.relation_type = $relation_type,
    r.status = $status,
    r.basis_hash = $basis_hash
"""

DELETE_MANAGEMENT_RELATIONS = """
// knowledge-delete-management-relation
MATCH (s:KnowledgeDocument)-[r:DOCUMENT_RELATION]->(t:KnowledgeDocument)
WHERE s.id IN $scope AND t.id IN $scope AND NOT r.relation_key IN $keep
DELETE r
"""

REVISION_QUERY = """
// knowledge-revision
MATCH (r:DocumentRevision {document_id: $id})
RETURN max(r.revision) AS revision, max(r.embedding_input_hash) AS embedding_input_hash
"""

MERGE_REVISION = """
// knowledge-merge-revision
MERGE (r:DocumentRevision {document_id: $id, revision: $revision})
SET r.embedding_input_hash = $embedding_input_hash,
    r.embedding_model = $embedding_model,
    r.embedding_revision = $embedding_revision,
    r.published = true
"""

VERIFY_PUBLISHED = """
// knowledge-verify
UNWIND $published AS id
OPTIONAL MATCH (n:Note {id: id})
OPTIONAL MATCH (n)-[:HAS_CHUNK]->(c:Chunk)
RETURN id AS id, n.id IS NOT NULL AS has_note, count(c) AS chunk_count
"""

VERIFY_WITHHELD = """
// knowledge-verify-withheld
UNWIND $withheld AS id
OPTIONAL MATCH (n:Note {id: id})
RETURN id AS id, n.id IS NOT NULL AS has_note
"""

VERIFY_INDEX = """
// knowledge-verify-index
SHOW INDEXES YIELD name, type, state
WHERE name = 'portfolio_chunk_embedding'
RETURN name, type, state
"""


class MigrationVerificationError(KnowledgeMigrationError):
    """The data transaction committed, but the follow-up read did not match."""

    def __init__(self) -> None:
        super().__init__("verification_failed")
        self.committed = True


def db_fingerprint(rows: list[dict[str, Any]]) -> str:
    payload = [
        {"id": row.get("id"), "embedding_input_hash": row.get("embedding_input_hash")}
        for row in sorted(rows, key=lambda item: str(item.get("id") or ""))
    ]
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256_text("neo4j-note-v1\n" + encoded)


def semantic_merge_query(relation_type: str) -> str:
    if relation_type not in ALLOWED_RELATION_TYPES or not _TYPE.match(relation_type):
        raise MigrationApplyDisabled("relation_type_not_rag")
    return (
        "// knowledge-merge-semantic\n"
        "MATCH (a:Note {id: $source_id})\n"
        "MATCH (b:Note {id: $target_id})\n"
        f"MERGE (a)-[r:{relation_type}]->(b)\n"
        "SET r.status = $status, r.basis_hash = $basis_hash, r.relation_key = $relation_key"
    )


def _rows(result: Any) -> list[dict[str, Any]]:
    if result is None:
        return []
    if isinstance(result, list):
        return result
    return [dict(row) for row in result]


class Neo4jMigrationRepository:
    """Incremental writer. ``permit_live`` defaults to false."""

    def apply(
        self,
        session,
        actions: dict[str, Any],
        *,
        permit_live: bool = False,
        expected_db_fingerprint: str,
        embedding_model: str,
        embedding_revision: str | None,
        embedding_dimension: int,
        chunking_strategy: str = "structure",
        vector_index_required: bool = True,
    ) -> dict[str, Any]:
        if not permit_live:
            raise MigrationApplyDisabled("live_migration_not_permitted")
        if not embedding_revision:
            raise MigrationApplyDisabled("embedding_revision_required")
        for statement in management_schema_statements():
            session.run(statement)
        metadata = {
            "embedding_model": embedding_model,
            "embedding_revision": embedding_revision,
            "embedding_dimension": embedding_dimension,
            "chunking_strategy": chunking_strategy,
        }

        def _work(tx) -> None:
            current = db_fingerprint(_rows(tx.run(FINGERPRINT_QUERY)))
            if current != expected_db_fingerprint:
                raise MigrationApplyDisabled("projection_drift")
            published = set(actions["published_ids"])
            withheld = [
                item["id"]
                for item in actions["prepared"]
                if item["action"] == "withhold_search" and item["id"] not in actions["display_ids"]
            ]
            for item in actions["prepared"]:
                if item["action"] != "publish_rag":
                    tx.run(REMOVE_SEARCH, id=item["id"])
                    tx.run(REMOVE_MANAGEMENT, id=item["id"])
                    continue
                codes = restricted_line_codes(item["body"])
                redacted = bool(codes)
                stored_body = item["text"] if redacted else item["body"]
                params = {
                    "id": item["id"],
                    "type": item["type"],
                    "title": item["title"],
                    "text": item["text"],
                    "retrieval_text": item["text"],
                    "stored_body": stored_body,
                    "body_redacted": redacted,
                    "legacy_approval": item["legacy_approval"],
                    "admin_publication_approval": "reviewer_selected",
                    "third_party": item["third_party"],
                    "embedding_input_hash": item["embedding_input_hash"],
                    "embedding": item["embedding"],
                    "chunk_id": f"{item['id']}::chunk-0",
                    **metadata,
                }
                tx.run(MERGE_DOCUMENT, **params)
                tx.run(MERGE_NOTE, **params)
                tx.run(DELETE_STALE_CHUNKS, id=item["id"], keep_id=params["chunk_id"])
                tx.run(MERGE_CHUNK, **params)
                revision_rows = _rows(tx.run(REVISION_QUERY, id=item["id"]))
                current_revision = 0
                current_hash = None
                if revision_rows and revision_rows[0].get("revision"):
                    current_revision = int(revision_rows[0]["revision"])
                    current_hash = revision_rows[0].get("embedding_input_hash")
                revision = current_revision if current_hash == item["embedding_input_hash"] and current_revision else current_revision + 1
                if revision < 1:
                    revision = 1
                tx.run(
                    MERGE_REVISION,
                    id=item["id"],
                    revision=revision,
                    embedding_input_hash=item["embedding_input_hash"],
                    **metadata,
                )
            for document_id in actions["display_ids"]:
                tx.run(REMOVE_SEARCH, id=document_id)
                tx.run(MERGE_DISPLAY, id=document_id)
            scope = sorted(published | set(withheld) | set(actions["display_ids"]))
            tx.run(
                DELETE_SEMANTIC,
                scope=scope,
                keep=sorted(actions["semantic"]),
            )
            for relation in actions["semantic"].values():
                tx.run(semantic_merge_query(relation["relation_type"]), **relation)
            tx.run(
                DELETE_MANAGEMENT_RELATIONS,
                scope=sorted(published),
                keep=sorted(actions["management_relations"]),
            )
            for relation in actions["management_relations"].values():
                tx.run(MERGE_MANAGEMENT_RELATION, **relation)

        session.execute_write(_work)
        verified = session.execute_read(
            lambda tx: self._verify(
                tx,
                actions,
                vector_index_required=vector_index_required,
            )
        )
        if not verified:
            raise MigrationVerificationError()
        return {
            "committed": True,
            "verified": True,
            "live_writes": 1,
            "published_ids": list(actions["published_ids"]),
        }

    def _verify(self, tx, actions: dict[str, Any], *, vector_index_required: bool) -> bool:
        published = list(actions["published_ids"])
        withheld = [
            item["id"]
            for item in actions["prepared"]
            if item["action"] == "withhold_search" and item["id"] not in actions["display_ids"]
        ]
        if published:
            for row in _rows(tx.run(VERIFY_PUBLISHED, published=published)):
                if not row.get("has_note") or int(row.get("chunk_count") or 0) != 1:
                    return False
        if withheld:
            for row in _rows(tx.run(VERIFY_WITHHELD, withheld=withheld)):
                if row.get("has_note"):
                    return False
        if vector_index_required:
            indexes = _rows(tx.run(VERIFY_INDEX))
            if not any(row.get("state") == "ONLINE" for row in indexes):
                return False
        return True


def restore_scoped(
    session,
    payload: dict[str, Any],
    *,
    permit_live: bool = False,
    scope_note_ids: list[str],
) -> dict[str, Any]:
    """Upsert a backup inside ``scope_note_ids`` and leave every other note."""
    if not permit_live:
        raise MigrationApplyDisabled("live_restore_disabled")
    if payload.get("hash_only") is True:
        raise MigrationApplyDisabled("hash_only_backup_rejected")
    scope = set(scope_note_ids)

    def _work(tx) -> None:
        notes = payload.get("notes") or {}
        chunks = payload.get("chunks") or {}
        for note_id, props in notes.items():
            if note_id not in scope:
                continue
            tx.run(
                MERGE_NOTE,
                id=note_id,
                type=props.get("type") or "",
                title=props.get("title") or "",
                text=props.get("text") or "",
                embedding_model=props.get("embedding_model"),
                embedding_revision=props.get("embedding_revision"),
                embedding_input_hash=props.get("embedding_input_hash"),
            )
        keep_chunks = {chunk_id for chunk_id, chunk in chunks.items() if chunk.get("note_id") in scope}
        for note_id in scope:
            owned = [chunk_id for chunk_id, chunk in chunks.items() if chunk.get("note_id") == note_id]
            keep_id = owned[0] if owned else ""
            tx.run(DELETE_STALE_CHUNKS, id=note_id, keep_id=keep_id)
        for chunk_id, chunk in chunks.items():
            if chunk_id not in keep_chunks:
                continue
            if "embedding" not in chunk:
                raise MigrationApplyDisabled("chunk_embedding_missing")
            tx.run(
                MERGE_CHUNK,
                id=chunk.get("note_id"),
                chunk_id=chunk_id,
                text=chunk.get("text") or "",
                embedding=chunk.get("embedding"),
                embedding_model=chunk.get("embedding_model"),
                embedding_revision=chunk.get("embedding_revision"),
                embedding_input_hash=chunk.get("embedding_input_hash"),
            )
        semantic = payload.get("semantic_relationships") or {}
        tx.run(DELETE_SEMANTIC, scope=sorted(scope), keep=sorted(semantic))
        for relation in semantic.values():
            if relation["source_id"] not in scope or relation["target_id"] not in scope:
                continue
            tx.run(semantic_merge_query(relation["relation_type"]), **relation)

    session.execute_write(_work)
    return {"restored": True, "scope_note_ids": sorted(scope), "live_writes": 1}


def missing_live_gates(
    *,
    permit_live: bool,
    approved_manifest: Path | None,
    backup_path: Path | None,
    snapshot_path: Path | None,
    plan_confirmed: bool,
    pii_cleared: bool,
) -> list[str]:
    """Return the gates that still block a production write. Does not open Neo4j."""
    from app.knowledge.legacy import assert_manifest_destination

    missing: list[str] = []
    if not permit_live:
        missing.append("live_migration_not_permitted")
    if approved_manifest is None or not approved_manifest.is_file():
        missing.append("approved_manifest_required")
    else:
        try:
            assert_manifest_destination(approved_manifest)
        except MigrationApplyDisabled:
            missing.append("evaluation_snapshot_overwrite_refused")
    if backup_path is None or not backup_path.is_file():
        missing.append("recovery_backup_required")
    elif snapshot_path is not None and backup_path.resolve() == snapshot_path.resolve():
        missing.append("backup_must_differ_from_evaluation_snapshot")
    if snapshot_path is None or not snapshot_path.is_file():
        missing.append("evaluation_snapshot_required")
    if not plan_confirmed:
        missing.append("plan_not_confirmed")
    if not pii_cleared:
        missing.append("pii_validation_required")
    return missing

