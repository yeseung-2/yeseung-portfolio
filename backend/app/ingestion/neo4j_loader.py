from __future__ import annotations

import logging
from typing import Any, Sequence

from app.ingestion.neo4j_schema import (
    VECTOR_INDEX_NAME,
    assert_safe_relation_type,
    check_vector_index_conflicts,
    constraint_statements,
    vector_index_create_statement,
)
from app.ingestion.schemas import ChunkRecord, NoteRecord, RelationRecord

logger = logging.getLogger(__name__)


class Neo4jIngestError(Exception):
    pass


class Neo4jIndexConflictError(Neo4jIngestError):
    pass


class Neo4jIngestVerifier:
    def __init__(
        self,
        expected_notes: int,
        expected_chunks: int,
        expected_semantic_rels: int,
        *,
        note_ids: list[str],
        chunk_ids: list[str],
    ):
        self.expected_notes = expected_notes
        self.expected_chunks = expected_chunks
        self.expected_semantic_rels = expected_semantic_rels
        self.note_ids = note_ids
        self.chunk_ids = chunk_ids


def merge_note(session, note: NoteRecord, kb_version: str) -> None:
    session.run(
        """
        MERGE (n:Note {id: $id})
        SET n.type = $type,
            n.title = $title,
            n.text = $text,
            n.source = $source,
            n.verification_scope = $verification_scope,
            n.visibility = $visibility,
            n.verified = $verified,
            n.kb_version = $kb_version
        """,
        id=note.id,
        type=note.type,
        title=note.title,
        text=note.text,
        source=list(note.source),
        verification_scope=note.verification_scope,
        visibility=note.visibility,
        verified=note.verified,
        kb_version=kb_version,
    )


def merge_chunk(
    session,
    chunk: ChunkRecord,
    embedding: Sequence[float],
    *,
    embedding_model: str,
    embedding_revision: str | None,
) -> None:
    session.run(
        """
        MERGE (c:Chunk {id: $id})
        SET c.note_id = $note_id,
            c.text = $text,
            c.chunk_index = $chunk_index,
            c.embedding = $embedding,
            c.embedding_model = $embedding_model,
            c.embedding_revision = $embedding_revision
        WITH c
        MATCH (n:Note {id: $note_id})
        MERGE (n)-[:HAS_CHUNK]->(c)
        """,
        id=chunk.id,
        note_id=chunk.note_id,
        text=chunk.text,
        chunk_index=chunk.chunk_index,
        embedding=list(embedding),
        embedding_model=embedding_model,
        embedding_revision=embedding_revision,
    )


def merge_semantic_relation(
    session,
    relation: RelationRecord,
    *,
    allowed_types: frozenset[str],
) -> None:
    rel_type = assert_safe_relation_type(relation.type, allowed_types)
    # rel_type validated; only whitelisted literals reach the query
    session.run(
        f"""
        MATCH (s:Note {{id: $source_id}})
        MATCH (t:Note {{id: $target_id}})
        MERGE (s)-[r:{rel_type}]->(t)
        SET r.status = $status,
            r.basis = $basis
        """,
        source_id=relation.source_id,
        target_id=relation.target_id,
        status=relation.status,
        basis=relation.basis,
    )


def setup_schema(session) -> dict[str, Any]:
    for stmt in constraint_statements():
        session.run(stmt)

    existing = list(
        session.run("SHOW INDEXES YIELD name, type, labelsOrTypes, properties, state")
    )
    existing_dicts = [dict(r) for r in existing]
    conflicts = check_vector_index_conflicts(existing_dicts)
    index_status = "unknown"

    for row in existing_dicts:
        if row.get("name") == VECTOR_INDEX_NAME:
            index_status = row.get("state", "unknown")
            props = row.get("properties") or []
            if props != ["embedding"]:
                raise Neo4jIndexConflictError(
                    f"index {VECTOR_INDEX_NAME} property mismatch"
                )
            break
    else:
        if conflicts:
            raise Neo4jIndexConflictError("; ".join(conflicts))
        session.run(vector_index_create_statement())
        index_status = "CREATED"

    refresh = session.run(
        "SHOW INDEXES YIELD name, state WHERE name = $name",
        name=VECTOR_INDEX_NAME,
    ).single()
    if refresh and refresh.get("state"):
        index_status = refresh.get("state")

    return {"vector_index": VECTOR_INDEX_NAME, "vector_index_state": index_status}


def verify_ingest(session, verifier: Neo4jIngestVerifier) -> dict[str, Any]:
    note_count = session.run(
        "MATCH (n:Note) WHERE n.id IN $ids RETURN count(n) AS c",
        ids=verifier.note_ids,
    ).single()["c"]
    chunk_count = session.run(
        "MATCH (c:Chunk) WHERE c.id IN $ids RETURN count(c) AS c",
        ids=verifier.chunk_ids,
    ).single()["c"]
    has_chunk = session.run(
        """
        MATCH (n:Note)-[r:HAS_CHUNK]->(c:Chunk)
        WHERE c.id IN $chunk_ids
        RETURN count(r) AS c
        """,
        chunk_ids=verifier.chunk_ids,
    ).single()["c"]
    semantic = session.run(
        """
        MATCH (a:Note)-[r]->(b:Note)
        WHERE a.id IN $note_ids AND b.id IN $note_ids
          AND type(r) <> 'HAS_CHUNK'
        RETURN count(r) AS c
        """,
        note_ids=verifier.note_ids,
    ).single()["c"]

    ok = (
        note_count == verifier.expected_notes
        and chunk_count == verifier.expected_chunks
        and has_chunk == verifier.expected_chunks
        and semantic == verifier.expected_semantic_rels
    )

    return {
        "ok": ok,
        "note_count": note_count,
        "chunk_count": chunk_count,
        "has_chunk_relations": has_chunk,
        "semantic_relations": semantic,
        "expected": {
            "notes": verifier.expected_notes,
            "chunks": verifier.expected_chunks,
            "semantic_relations": verifier.expected_semantic_rels,
        },
    }