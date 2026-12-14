from __future__ import annotations

import time
from typing import Literal

import numpy as np

from app.ingestion.schema_allowlist import ALLOWED_RELATION_TYPES
from app.retrieval.config import RetrievalConfig
from app.retrieval.models import (
    EvidenceItem,
    GraphCandidateRecord,
    GraphHop,
    RetrievalResult,
    RetrievalTrace,
)
from app.retrieval.scoring import cosine_similarity, rank_sort_key, relation_weight
from app.retrieval.store import RetrievalStore, StoredNote
from app.retrieval.textutil import estimate_tokens, public_source_labels

Mode = Literal["vector_only", "hybrid"]


def is_eligible(note: StoredNote, policy: dict) -> bool:
    if note.visibility != policy.get("required_visibility", "public"):
        return False
    if policy.get("require_verified", True) and not note.verified:
        return False
    excluded = policy.get("rag_exclude_note_ids") or frozenset()
    blocked = policy.get("blocked_note_ids") or frozenset()
    if note.note_id in excluded or note.note_id in blocked:
        return False
    if policy.get("operational_managed_only"):
        if not note.managed_publication:
            return False
    return True


def _hubs(policy: dict) -> frozenset[str]:
    return frozenset(policy.get("profile_hub_note_ids") or ())


class _Candidate:
    def __init__(self, note: StoredNote) -> None:
        self.note = note
        self.vector_score: float | None = None
        self.graph_score: float | None = None
        self.index_score: float | None = None
        self.query_cosine: float | None = None
        self.hops: list[GraphHop] = []
        self.chunk_id: str | None = note.chunk_id
        self.from_vector = False

    @property
    def rank_score(self) -> float | None:
        return self.query_cosine

    @property
    def retrieval_type(self) -> str:
        if self.from_vector and self.graph_score is not None:
            return "both"
        if self.graph_score is not None and not self.from_vector:
            return "graph"
        return "vector"


def retrieve(
    store: RetrievalStore,
    query_embedding: np.ndarray,
    config: RetrievalConfig,
    policy: dict,
    *,
    mode: Mode = "hybrid",
    token_counter=estimate_tokens,
) -> RetrievalResult:
    started = time.perf_counter()
    hubs = _hubs(policy)
    hits = store.vector_search(query_embedding, config.vector_top_k)
    candidates: dict[str, _Candidate] = {}

    for note, index_score in hits:
        if not is_eligible(note, policy):
            continue
        note = _with_embedding(store, note)
        cosine = _query_cosine(query_embedding, note)
        cand = candidates.setdefault(note.note_id, _Candidate(note))
        cand.from_vector = True
        cand.note = note
        cand.chunk_id = note.chunk_id or cand.chunk_id
        if cand.index_score is None or index_score > cand.index_score:
            cand.index_score = index_score
        if cosine is not None and (cand.query_cosine is None or cosine > cand.query_cosine):
            cand.query_cosine = cosine
            cand.vector_score = cosine

    vector_ids = [nid for nid, c in candidates.items() if c.from_vector]
    ranked_vector = sorted(
        (candidates[nid] for nid in vector_ids),
        key=lambda c: rank_sort_key(c.rank_score, c.note.note_id),
    )

    graph_records: list[GraphCandidateRecord] = []
    skipped: str | None = None
    if mode == "vector_only":
        skipped = "mode_vector_only"
    elif not ranked_vector:
        skipped = "no_vector_seeds"
    elif (ranked_vector[0].query_cosine or 0.0) < config.graph_expand_min_seed_score:
        skipped = "seed_score_below_threshold"
    elif config.graph_max_hops < 1 or config.graph_max_added_notes < 1:
        skipped = "graph_expansion_disabled"
    else:
        seeds = [c for c in ranked_vector[: config.graph_seed_top_k] if c.note.note_id not in hubs]
        if not seeds:
            skipped = "seeds_are_profile_hubs"
        else:
            graph_records = _expand(
                store,
                query_embedding,
                seeds,
                candidates,
                config,
                policy,
                hubs,
            )

    ordered = sorted(
        candidates.values(),
        key=lambda c: rank_sort_key(c.rank_score, c.note.note_id),
    )
    limited = ordered[: config.final_max_notes]
    dropped = [c.note.note_id for c in ordered[config.final_max_notes :]]

    evidence: list[EvidenceItem] = []
    used_tokens = 0
    for cand in limited:
        if not is_eligible(cand.note, policy):
            dropped.append(cand.note.note_id)
            continue
        body = f"{cand.note.title}\n{cand.note.text}".strip()
        tokens = token_counter(body)
        if evidence and used_tokens + tokens > config.context_token_budget:
            dropped.append(cand.note.note_id)
            continue
        if not evidence and tokens > config.context_token_budget:
            dropped.append(cand.note.note_id)
            continue
        used_tokens += tokens
        evidence.append(
            EvidenceItem(
                note_id=cand.note.note_id,
                chunk_id=cand.chunk_id,
                title=cand.note.title,
                text=cand.note.text,
                source=public_source_labels(cand.note.source),
                retrieval_type=cand.retrieval_type,  # type: ignore[arg-type]
                vector_score=cand.vector_score,
                graph_score=cand.graph_score,
                index_score=cand.index_score,
                query_cosine=cand.query_cosine,
                rank_score=cand.rank_score,
                graph_path=cand.hops,
                token_estimate=tokens,
            )
        )

    selected_ids = {item.note_id for item in evidence}
    for record in graph_records:
        if record.rejection_reason is None and record.note_id not in selected_ids:
            record.rejection_reason = "outside_final_k"
            record.selected = False
        elif record.note_id in selected_ids and record.rejection_reason is None:
            record.selected = True

    pool_ids = []
    for record in graph_records:
        if record.rejection_reason in {None, "outside_final_k"} and record.note_id not in pool_ids:
            if record.note_id not in {c.note.note_id for c in ranked_vector}:
                pool_ids.append(record.note_id)
    selected_graph = [
        item.note_id for item in evidence if item.retrieval_type == "graph"
    ]
    rejected = []
    for record in graph_records:
        if record.rejection_reason and record.note_id not in rejected:
            rejected.append(record.note_id)

    latency_ms = (time.perf_counter() - started) * 1000
    trace = RetrievalTrace(
        mode=mode,
        vector_note_ids=[c.note.note_id for c in ranked_vector],
        graph_added_note_ids=pool_ids,
        graph_candidate_ids=_unique([record.note_id for record in graph_records]),
        selected_graph_note_ids=selected_graph,
        rejected_graph_candidate_ids=rejected,
        graph_candidates=graph_records,
        dropped_note_ids=dropped,
        expansion_skipped_reason=skipped,
        context_token_estimate=used_tokens,
        config={
            "vector_top_k": config.vector_top_k,
            "graph_seed_top_k": config.graph_seed_top_k,
            "graph_max_hops": config.graph_max_hops,
            "graph_max_neighbors_per_seed": config.graph_max_neighbors_per_seed,
            "graph_max_added_notes": config.graph_max_added_notes,
            "final_max_notes": config.final_max_notes,
            "context_token_budget": config.context_token_budget,
            "metric_k": config.final_max_notes,
            "rank_score": "query_cosine",
            "index_score": "diagnostic_only",
        },
        latency_ms=round(latency_ms, 2),
    )
    return RetrievalResult(evidence=evidence, trace=trace)


def _expand(
    store: RetrievalStore,
    query_embedding: np.ndarray,
    seeds: list[_Candidate],
    candidates: dict[str, _Candidate],
    config: RetrievalConfig,
    policy: dict,
    hubs: frozenset[str],
) -> list[GraphCandidateRecord]:
    records: list[GraphCandidateRecord] = []
    kept: list[tuple[float, str, GraphHop, StoredNote]] = []

    for seed in seeds:
        if seed.note.note_id in hubs:
            continue
        scored: list[tuple[float, str, GraphHop, StoredNote]] = []
        seen: set[tuple[str, str]] = set()
        for edge, direction in store.neighbors(seed.note.note_id, 0):
            if edge.rel_type not in ALLOWED_RELATION_TYPES:
                continue
            neighbor_id = edge.target_id if direction == "outgoing" else edge.source_id
            pair = (neighbor_id, edge.rel_type)
            if pair in seen:
                continue
            seen.add(pair)
            weight = relation_weight(edge.rel_type)
            if neighbor_id in hubs:
                records.append(
                    _record(neighbor_id, seed.note.note_id, edge.rel_type, direction, weight, None, "profile_hub_not_expanded")
                )
                continue
            neighbor = store.get_note(neighbor_id)
            if neighbor is None or not is_eligible(neighbor, policy):
                records.append(
                    _record(neighbor_id, seed.note.note_id, edge.rel_type, direction, weight, None, "ineligible")
                )
                continue
            if neighbor.embedding is None:
                records.append(
                    _record(neighbor_id, seed.note.note_id, edge.rel_type, direction, weight, None, "missing_embedding")
                )
                continue
            cosine = cosine_similarity(query_embedding, neighbor.embedding)
            hop = GraphHop(
                seed_note_id=seed.note.note_id,
                neighbor_note_id=neighbor_id,
                rel_type=edge.rel_type,
                direction=direction,  # type: ignore[arg-type]
                relation_weight=weight,
                query_cosine=cosine,
            )
            if cosine < config.min_graph_cosine:
                records.append(
                    _record(neighbor_id, seed.note.note_id, edge.rel_type, direction, weight, cosine, "below_min_cosine")
                )
                continue
            scored.append((cosine, neighbor_id, hop, neighbor))
        scored.sort(key=lambda item: rank_sort_key(item[0], item[1]))
        for index, item in enumerate(scored):
            cosine, neighbor_id, hop, neighbor = item
            if index >= config.graph_max_neighbors_per_seed:
                records.append(
                    _record(neighbor_id, seed.note.note_id, hop.rel_type, hop.direction, hop.relation_weight, cosine, "neighbor_cap")
                )
                continue
            kept.append(item)

    best: dict[str, tuple[float, GraphHop, StoredNote]] = {}
    for cosine, neighbor_id, hop, neighbor in kept:
        current = best.get(neighbor_id)
        if current is None or cosine > current[0]:
            best[neighbor_id] = (cosine, hop, neighbor)

    fresh = sorted(
        (
            (neighbor_id, cosine, hop, neighbor)
            for neighbor_id, (cosine, hop, neighbor) in best.items()
            if neighbor_id not in candidates or not candidates[neighbor_id].from_vector
        ),
        key=lambda item: rank_sort_key(item[1], item[0]),
    )
    admitted = 0
    for neighbor_id, cosine, hop, neighbor in fresh:
        if admitted >= config.graph_max_added_notes:
            records.append(
                _record(neighbor_id, hop.seed_note_id, hop.rel_type, hop.direction, hop.relation_weight, cosine, "graph_pool_cap")
            )
            continue
        admitted += 1
        cand = candidates.setdefault(neighbor_id, _Candidate(neighbor))
        cand.note = neighbor
        cand.chunk_id = neighbor.chunk_id or cand.chunk_id
        cand.query_cosine = cosine
        cand.graph_score = cosine
        cand.hops.append(hop)
        records.append(
            _record(neighbor_id, hop.seed_note_id, hop.rel_type, hop.direction, hop.relation_weight, cosine, None)
        )

    for neighbor_id, (cosine, hop, neighbor) in best.items():
        cand = candidates.get(neighbor_id)
        if cand is None or not cand.from_vector:
            continue
        cand.graph_score = cosine
        cand.hops.append(hop)
        records.append(
            _record(neighbor_id, hop.seed_note_id, hop.rel_type, hop.direction, hop.relation_weight, cosine, None)
        )
    return records


def _record(
    note_id: str,
    seed_id: str,
    rel_type: str,
    direction: str,
    weight: float | None,
    cosine: float | None,
    reason: str | None,
) -> GraphCandidateRecord:
    return GraphCandidateRecord(
        note_id=note_id,
        seed_note_id=seed_id,
        rel_type=rel_type,
        direction=direction,  # type: ignore[arg-type]
        query_cosine=cosine,
        relation_weight=weight,
        rank_score=cosine,
        selected=False,
        rejection_reason=reason,
    )


def _with_embedding(store: RetrievalStore, note: StoredNote) -> StoredNote:
    if note.embedding is not None:
        return note
    loaded = store.get_note(note.note_id)
    return loaded if loaded is not None else note


def _query_cosine(query_embedding: np.ndarray, note: StoredNote) -> float | None:
    if note.embedding is None:
        return None
    return cosine_similarity(query_embedding, note.embedding)


def _unique(values: list[str]) -> list[str]:
    seen: list[str] = []
    for value in values:
        if value not in seen:
            seen.append(value)
    return seen
