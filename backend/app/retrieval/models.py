from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

RetrievalMode = Literal["vector_only", "hybrid"]
RetrievalType = Literal["vector", "graph", "both"]


class GraphHop(BaseModel):
    seed_note_id: str
    neighbor_note_id: str
    rel_type: str
    direction: Literal["outgoing", "incoming"]
    relation_weight: float | None = None
    query_cosine: float | None = None


class EvidenceItem(BaseModel):
    note_id: str
    chunk_id: str | None = None
    title: str
    text: str
    source: list[str] = Field(default_factory=list)
    retrieval_type: RetrievalType
    vector_score: float | None = None
    graph_score: float | None = None
    index_score: float | None = None
    query_cosine: float | None = None
    rank_score: float | None = None
    graph_path: list[GraphHop] = Field(default_factory=list)
    token_estimate: int = 0


class GraphCandidateRecord(BaseModel):
    note_id: str
    seed_note_id: str
    rel_type: str
    direction: Literal["outgoing", "incoming"]
    query_cosine: float | None = None
    relation_weight: float | None = None
    rank_score: float | None = None
    selected: bool = False
    rejection_reason: str | None = None


class RetrievalTrace(BaseModel):
    mode: RetrievalMode
    vector_note_ids: list[str] = Field(default_factory=list)
    graph_added_note_ids: list[str] = Field(default_factory=list)
    graph_candidate_ids: list[str] = Field(default_factory=list)
    selected_graph_note_ids: list[str] = Field(default_factory=list)
    rejected_graph_candidate_ids: list[str] = Field(default_factory=list)
    graph_candidates: list[GraphCandidateRecord] = Field(default_factory=list)
    dropped_note_ids: list[str] = Field(default_factory=list)
    expansion_skipped_reason: str | None = None
    context_token_estimate: int = 0
    config: dict[str, Any] = Field(default_factory=dict)
    latency_ms: float = 0.0


class RetrievalResult(BaseModel):
    evidence: list[EvidenceItem]
    trace: RetrievalTrace
