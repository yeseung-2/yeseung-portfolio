"""Unified ranking scores for HybridRAG.

index_score
    Neo4j db.index.vector.queryNodes cosine score, mapped into [0, 1] as
    (1 + cosine) / 2. Kept for diagnosis. Not used to order candidates.

query_cosine / rank_score
    cosine_similarity(query embedding, stored chunk embedding) for every
    vector hit and every graph neighbor. Same function and same query vector.
    Sort by rank_score descending, then note_id ascending.

relation_weight
    Stored on the graph hop. Not multiplied into rank_score.

Graph pool
    Score every semantic neighbor, then keep the best
    graph_max_neighbors_per_seed per seed. Admit at most
    graph_max_added_notes graph-only notes into the pool. Final evidence is
    the top final_max_notes by rank_score that fit the token budget.
    Rejected neighbors stay in the trace and are not evidence.

Expansion gate
    Hybrid only. Seeds are the top graph_seed_top_k vector notes that are
    not profile hubs, and only when the best query_cosine is at least
    graph_expand_min_seed_score. A hub may still be a vector hit. It is not
    used as a seed or as an expansion neighbor.
"""

from __future__ import annotations

import numpy as np

RELATION_WEIGHTS: dict[str, float] = {
    "ELABORATES": 1.05,
    "RELATED_TO": 1.02,
    "RELATED_EXPERIENCE": 1.02,
    "HAS_RELATED_EXPERIENCE": 1.0,
    "INCLUDES_PROJECT": 1.0,
    "HAS_WORK_EXPERIENCE": 0.98,
    "HAS_EDUCATION": 0.98,
}


def cosine_similarity(left: np.ndarray, right: np.ndarray) -> float:
    a = np.asarray(left, dtype=np.float64)
    b = np.asarray(right, dtype=np.float64)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)


def relation_weight(rel_type: str) -> float:
    weight = RELATION_WEIGHTS.get(rel_type, 1.0)
    return min(1.05, max(0.95, weight))


def graph_score(query_cosine: float, rel_type: str) -> float:
    """Legacy weighted score. Not used for ranking."""
    return query_cosine * relation_weight(rel_type)


def rank_sort_key(rank_score: float | None, note_id: str) -> tuple[float, str]:
    """Higher cosine first. Equal cosine breaks by note_id ascending."""
    score = rank_score if rank_score is not None else float("-inf")
    return (-score, note_id)
