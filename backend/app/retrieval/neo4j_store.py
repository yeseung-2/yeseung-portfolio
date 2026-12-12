"""Read-only Neo4j retrieval. Does not create or update relationships."""

from __future__ import annotations

import numpy as np

from app.ingestion.neo4j_schema import VECTOR_INDEX_NAME
from app.ingestion.schema_allowlist import ALLOWED_RELATION_TYPES
from app.retrieval.scoring import cosine_similarity
from app.retrieval.store import StoredEdge, StoredNote

_VECTOR_CYPHER = """
CALL db.index.vector.queryNodes($index_name, $top_k, $embedding)
YIELD node, score
MATCH (n:Note {id: node.note_id})
WHERE n.visibility = 'public' AND n.verified = true
RETURN node.id AS chunk_id,
       node.note_id AS note_id,
       n.title AS title,
       n.text AS text,
       n.source AS source,
       n.visibility AS visibility,
       n.verified AS verified,
       node.embedding AS embedding,
       score AS score
ORDER BY score DESC
"""

_NEIGHBOR_CYPHER = """
MATCH (n:Note {id: $note_id})-[r]-(m:Note)
WHERE type(r) <> 'HAS_CHUNK'
  AND type(r) IN $allowed_types
  AND coalesce(r.status, 'source_reviewed') = 'source_reviewed'
  AND m.visibility = 'public'
  AND m.verified = true
RETURN type(r) AS rel_type,
       startNode(r).id AS source_id,
       endNode(r).id AS target_id,
       m.id AS neighbor_id,
       m.title AS title,
       m.text AS text,
       m.source AS source,
       m.visibility AS visibility,
       m.verified AS verified
"""

_CHUNK_EMBEDDING_CYPHER = """
MATCH (n:Note {id: $note_id})-[:HAS_CHUNK]->(c:Chunk)
WHERE c.embedding IS NOT NULL
RETURN c.id AS chunk_id, c.embedding AS embedding
LIMIT 1
"""


class Neo4jRetrievalStore:
    def __init__(self, session) -> None:
        self._session = session
        self._allowed = sorted(ALLOWED_RELATION_TYPES)

    def vector_search(
        self, query_embedding: np.ndarray, top_k: int
    ) -> list[tuple[StoredNote, float]]:
        rows = self._session.run(
            _VECTOR_CYPHER,
            index_name=VECTOR_INDEX_NAME,
            top_k=top_k,
            embedding=query_embedding.tolist(),
        )
        hits: list[tuple[StoredNote, float]] = []
        for row in rows:
            embedding = row["embedding"]
            note = StoredNote(
                note_id=row["note_id"],
                title=row["title"] or "",
                text=row["text"] or "",
                source=list(row["source"] or []),
                visibility=row["visibility"] or "public",
                verified=bool(row["verified"]),
                chunk_id=row["chunk_id"],
                embedding=np.asarray(embedding, dtype=np.float64) if embedding is not None else None,
            )
            hits.append((note, float(row["score"])))
        return hits

    def neighbors(self, note_id: str, limit: int) -> list[tuple[StoredEdge, str]]:
        rows = self._session.run(
            _NEIGHBOR_CYPHER,
            note_id=note_id,
            allowed_types=self._allowed,
        )
        found: list[tuple[StoredEdge, str]] = []
        for row in rows:
            edge = StoredEdge(
                source_id=row["source_id"],
                target_id=row["target_id"],
                rel_type=row["rel_type"],
                status="source_reviewed",
            )
            direction = "outgoing" if row["source_id"] == note_id else "incoming"
            found.append((edge, direction))
        return found

    def get_note(self, note_id: str) -> StoredNote | None:
        row = self._session.run(
            """
            MATCH (n:Note {id: $note_id})
            OPTIONAL MATCH (n)-[:HAS_CHUNK]->(c:Chunk)
            RETURN n.title AS title, n.text AS text, n.source AS source,
                   n.visibility AS visibility, n.verified AS verified,
                   c.id AS chunk_id, c.embedding AS embedding
            LIMIT 1
            """,
            note_id=note_id,
        ).single()
        if row is None or (row["title"] is None and row["text"] is None):
            return None
        embedding = row["embedding"]
        vector = np.asarray(embedding, dtype=np.float64) if embedding is not None else None
        return StoredNote(
            note_id=note_id,
            title=row["title"] or "",
            text=row["text"] or "",
            source=list(row["source"] or []),
            visibility=row["visibility"] or "private",
            verified=bool(row["verified"]),
            chunk_id=row["chunk_id"],
            embedding=vector,
        )


def query_cosine_against_note(session, note_id: str, query_embedding: np.ndarray) -> float | None:
    row = session.run(_CHUNK_EMBEDDING_CYPHER, note_id=note_id).single()
    if row is None or row["embedding"] is None:
        return None
    return cosine_similarity(query_embedding, np.asarray(row["embedding"], dtype=np.float64))
