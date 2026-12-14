from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

import numpy as np

from app.retrieval.scoring import cosine_similarity


@dataclass
class StoredNote:
    note_id: str
    title: str
    text: str
    source: list[str] = field(default_factory=list)
    visibility: str = "public"
    verified: bool = True
    managed_publication: bool = True
    chunk_id: str | None = None
    embedding: np.ndarray | None = None


@dataclass
class StoredEdge:
    source_id: str
    target_id: str
    rel_type: str
    status: str = "source_reviewed"


class RetrievalStore(Protocol):
    def vector_search(
        self, query_embedding: np.ndarray, top_k: int
    ) -> list[tuple[StoredNote, float]]: ...

    def neighbors(self, note_id: str, limit: int) -> list[tuple[StoredEdge, str]]: ...

    def get_note(self, note_id: str) -> StoredNote | None: ...


class MemoryRetrievalStore:
    """In-memory read model for tests. No writes."""

    def __init__(self, notes: list[StoredNote], edges: list[StoredEdge]) -> None:
        self._notes = {note.note_id: note for note in notes}
        self._edges = list(edges)

    def vector_search(
        self, query_embedding: np.ndarray, top_k: int
    ) -> list[tuple[StoredNote, float]]:
        scored: list[tuple[StoredNote, float]] = []
        for note in self._notes.values():
            if note.embedding is None:
                continue
            if note.visibility != "public" or not note.verified:
                continue
            score = cosine_similarity(query_embedding, note.embedding)
            scored.append((note, score))
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:top_k]

    def neighbors(self, note_id: str, limit: int) -> list[tuple[StoredEdge, str]]:
        """Return semantic neighbors. limit <= 0 means no cap (caller ranks first)."""
        found: list[tuple[StoredEdge, str]] = []
        for edge in self._edges:
            if edge.rel_type == "HAS_CHUNK":
                continue
            if edge.status != "source_reviewed":
                continue
            if edge.source_id == note_id:
                found.append((edge, "outgoing"))
            elif edge.target_id == note_id:
                found.append((edge, "incoming"))
        if limit > 0:
            return found[:limit]
        return found

    def get_note(self, note_id: str) -> StoredNote | None:
        return self._notes.get(note_id)
