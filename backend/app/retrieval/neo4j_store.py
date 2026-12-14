"""Read-only Neo4j retrieval. Does not create or update relationships."""

from __future__ import annotations

import numpy as np

from app.ingestion.neo4j_schema import VECTOR_INDEX_NAME
from app.ingestion.schema_allowlist import ALLOWED_RELATION_TYPES
from app.retrieval.operational import OPERATIONAL_BLOCKED_NOTE_IDS, operational_cypher_filter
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

# Operational search filters first and ranks after. The vector index returns its
# global top k, so filtering its output would let unapproved notes push every
# approved note out of the result. The score uses the index's cosine scale.
_OPERATIONAL_VECTOR_CYPHER = """
MATCH (n:Note)-[:HAS_CHUNK]->(c:Chunk)
WHERE n.visibility = 'public' AND n.verified = true
  AND c.embedding IS NOT NULL
__OPERATIONAL__
WITH n, c, vector.similarity.cosine(c.embedding, $embedding) AS score
RETURN c.id AS chunk_id,
       n.id AS note_id,
       n.title AS title,
       n.text AS text,
       n.source AS source,
       n.visibility AS visibility,
       n.verified AS verified,
       n.managed_publication AS managed,
       c.embedding AS embedding,
       score AS score
ORDER BY score DESC
LIMIT $top_k
"""

_NEIGHBOR_CYPHER = """
MATCH (n:Note {id: $note_id})-[r]-(m:Note)
WHERE type(r) <> 'HAS_CHUNK'
  AND type(r) IN $allowed_types
  AND coalesce(r.status, 'source_reviewed') = 'source_reviewed'
  AND m.visibility = 'public'
  AND m.verified = true
__OPERATIONAL__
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
    def __init__(self, session, *, operational: bool = False) -> None:
        self._session = session
        self._allowed = sorted(ALLOWED_RELATION_TYPES)
        self.operational = operational
        # Only operational queries declare this parameter.
        self._blocked = {"blocked_ids": sorted(OPERATIONAL_BLOCKED_NOTE_IDS)} if operational else {}
        # A legacy edge is not used until publishing both endpoints takes it over.
        neighbor_filter = (
            " AND r.managed_publication = true" + operational_cypher_filter("m") if operational else ""
        )
        self._vector_cypher = (
            _OPERATIONAL_VECTOR_CYPHER.replace("__OPERATIONAL__", operational_cypher_filter("n"))
            if operational
            else _VECTOR_CYPHER
        )
        self._neighbor_cypher = _NEIGHBOR_CYPHER.replace("__OPERATIONAL__", neighbor_filter)

    def vector_search(
        self, query_embedding: np.ndarray, top_k: int
    ) -> list[tuple[StoredNote, float]]:
        scope = self._blocked if self.operational else {"index_name": VECTOR_INDEX_NAME}
        rows = self._session.run(
            self._vector_cypher,
            top_k=top_k,
            embedding=query_embedding.tolist(),
            **scope,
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
                managed_publication=not self.operational or row["managed"] is True,
                chunk_id=row["chunk_id"],
                embedding=np.asarray(embedding, dtype=np.float64) if embedding is not None else None,
            )
            hits.append((note, float(row["score"])))
        return hits

    def neighbors(self, note_id: str, limit: int) -> list[tuple[StoredEdge, str]]:
        rows = self._session.run(
            self._neighbor_cypher,
            note_id=note_id,
            allowed_types=self._allowed,
            **self._blocked,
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
        note_filter = operational_cypher_filter("n") if self.operational else ""
        row = self._session.run(
            "MATCH (n:Note {id: $note_id}) WHERE true "
            + note_filter
            + """
            OPTIONAL MATCH (n)-[:HAS_CHUNK]->(c:Chunk)
            RETURN n.title AS title, n.text AS text, n.source AS source,
                   n.visibility AS visibility, n.verified AS verified,
                   coalesce(n.managed_publication, false) AS managed,
                   c.id AS chunk_id, c.embedding AS embedding
            LIMIT 1
            """,
            note_id=note_id,
            **self._blocked,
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
            managed_publication=not self.operational or row["managed"] is True,
            chunk_id=row["chunk_id"],
            embedding=vector,
        )


def query_cosine_against_note(session, note_id: str, query_embedding: np.ndarray) -> float | None:
    row = session.run(_CHUNK_EMBEDDING_CYPHER, note_id=note_id).single()
    if row is None or row["embedding"] is None:
        return None
    return cosine_similarity(query_embedding, np.asarray(row["embedding"], dtype=np.float64))
