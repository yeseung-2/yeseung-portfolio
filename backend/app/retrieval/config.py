from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RetrievalConfig:
    """Initial experiment settings, not claimed optima."""

    vector_top_k: int = 5
    graph_seed_top_k: int = 3
    graph_max_hops: int = 1
    graph_max_neighbors_per_seed: int = 10
    graph_max_added_notes: int = 3
    final_max_notes: int = 8
    context_token_budget: int = 2500
    min_graph_cosine: float = 0.35
    graph_expand_min_seed_score: float = 0.30
    max_question_chars: int = 2000


def config_for_matched_k(base: RetrievalConfig, k: int) -> RetrievalConfig:
    """Same final note cap. Vector search retrieves at least k hits."""
    return RetrievalConfig(
        vector_top_k=max(base.vector_top_k, k),
        graph_seed_top_k=base.graph_seed_top_k,
        graph_max_hops=base.graph_max_hops,
        graph_max_neighbors_per_seed=base.graph_max_neighbors_per_seed,
        graph_max_added_notes=base.graph_max_added_notes,
        final_max_notes=k,
        context_token_budget=base.context_token_budget,
        min_graph_cosine=base.min_graph_cosine,
        graph_expand_min_seed_score=base.graph_expand_min_seed_score,
        max_question_chars=base.max_question_chars,
    )
