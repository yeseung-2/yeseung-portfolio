"""Operational search policy. These tests do not call Neo4j or an LLM."""

from __future__ import annotations

import numpy as np

from app.retrieval.config import RetrievalConfig
from app.retrieval.neo4j_store import Neo4jRetrievalStore
from app.retrieval.operational import operational_retrieval_policy
from app.retrieval.pipeline import retrieve
from app.retrieval.store import MemoryRetrievalStore, StoredEdge, StoredNote


def _note(note_id: str, *, managed: bool) -> StoredNote:
    vector = np.asarray([1.0, 0.0], dtype=np.float64)
    return StoredNote(
        note_id=note_id,
        title=note_id,
        text="synthetic",
        visibility="public",
        verified=True,
        managed_publication=managed,
        embedding=vector,
    )


def test_operational_pipeline_drops_unmanaged_notes_and_pro_001_at_every_stage():
    approved = _note("PRJ-001", managed=True)
    legacy = _note("PRJ-002", managed=False)
    blocked = _note("PRO-001", managed=True)
    store = MemoryRetrievalStore(
        [approved, legacy, blocked],
        [StoredEdge(source_id="PRJ-001", target_id="PRJ-002", rel_type="RELATED_TO")],
    )
    policy = operational_retrieval_policy({"required_visibility": "public", "require_verified": True})
    result = retrieve(
        store,
        np.asarray([1.0, 0.0], dtype=np.float64),
        RetrievalConfig(vector_top_k=5, graph_seed_top_k=3, graph_max_hops=1, graph_max_added_notes=3),
        policy,
    )
    ids = {item.note_id for item in result.evidence}
    assert ids == {"PRJ-001"}
    assert "PRO-001" not in result.trace.vector_note_ids
    assert "PRJ-002" not in result.trace.graph_added_note_ids


def test_evaluation_store_query_does_not_apply_the_operational_filter():
    class Session:
        def run(self, query, **_kwargs):
            self.query = query
            return []

    evaluation = Neo4jRetrievalStore(Session())
    operational = Neo4jRetrievalStore(Session(), operational=True)
    assert "PRO-001" not in evaluation._vector_cypher
    assert "managed_publication" not in evaluation._vector_cypher
    # Filtered before ranking: the operational query does not read the index top k.
    assert "queryNodes" not in operational._vector_cypher
    assert "publication_applied" in operational._vector_cypher
    assert operational._blocked == {"blocked_ids": ["PRO-001"]}
    assert "blocked_ids" not in evaluation._neighbor_cypher
    assert "r.managed_publication = true" in operational._neighbor_cypher
    assert "managed_publication" in operational._neighbor_cypher


def _ask(notes: list[StoredNote], edges: list[StoredEdge], answer: str, **note_changes):
    import json

    from app.llm.schemas import GenerateOutput
    from app.rag.service import answer_with_retrieval

    prompts: list[str] = []

    class Provider:
        def generate(self, payload, *, retry_transient=True):
            del retry_transient
            prompts.append(payload.user_prompt)
            return GenerateOutput(
                text=json.dumps({"status": "answered", "answer": "ok", "citations": [answer]}),
                provider="mock",
                model="mock",
                latency_ms=0.0,
            )

    class Store(MemoryRetrievalStore):
        def get_note(self, note_id):
            note = super().get_note(note_id)
            return note_changes.get(note_id.replace("-", "_"), note)

    body = answer_with_retrieval(
        question="프로젝트를 설명해 주세요",
        store=Store(notes, edges),
        embed_query=lambda _text: np.asarray([1.0, 0.0]),
        provider=Provider(),
        model_id="mock",
        policy=operational_retrieval_policy({"required_visibility": "public", "require_verified": True}),
    )
    return body, prompts


def test_prompt_and_citations_never_contain_unapproved_notes():
    approved, legacy, blocked = _note("PRJ-001", managed=True), _note("PRJ-002", managed=False), _note("PRO-001", managed=True)
    edges = [StoredEdge(source_id="PRJ-001", target_id="PRO-001", rel_type="RELATED_TO")]
    body, prompts = _ask([approved, legacy, blocked], edges, "PRJ-001")
    assert body["citations"] == ["PRJ-001"]
    assert len(prompts) == 1
    assert "PRJ-002" not in prompts[0]
    assert "PRO-001" not in prompts[0]
    refused, _prompts = _ask([approved, legacy, blocked], edges, "PRO-001")
    assert refused["citations"] == []
    assert "PRO-001" not in str(refused)


def test_no_llm_call_when_only_unapproved_notes_match():
    body, prompts = _ask([_note("PRJ-002", managed=False), _note("PRO-001", managed=True)], [], "PRJ-002")
    assert prompts == []
    assert body["status"] == "insufficient_evidence"


def test_final_check_drops_a_note_unpublished_after_the_search():
    body, prompts = _ask([_note("PRJ-001", managed=True)], [], "PRJ-001", PRJ_001=_note("PRJ-001", managed=False))
    assert prompts == []
    assert body["citations"] == []


def test_final_check_drops_personal_data_even_in_an_approved_note():
    note = _note("PRJ-001", managed=True)
    note.text = "생년월일 2000-01-01"
    body, prompts = _ask([note], [], "PRJ-001")
    assert prompts == []
    assert body["status"] == "insufficient_evidence"
