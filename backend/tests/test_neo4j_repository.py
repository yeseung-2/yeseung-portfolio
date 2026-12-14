"""Neo4j repository transactions against an in-memory session, not the live database."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from app.embedding import MODEL_ID
from app.knowledge.apply_engine import OfflineStore, prepare_migration_actions
from app.knowledge.errors import MigrationApplyDisabled
from app.knowledge.legacy import (
    ApprovedMigrationManifest,
    ReviewSelection,
    projection_fingerprint,
    review_corpus,
    source_fingerprint,
)
from app.knowledge.models import ProjectionNote, build_knowledge_document, build_relation
from app.knowledge.neo4j_repository import (
    MigrationVerificationError,
    Neo4jMigrationRepository,
    db_fingerprint,
    restore_scoped,
)

POLICY = {
    "approved_categories": ["프로젝트 상세 내용"],
    "approved_date": "2026-01-01",
    "third_party_handling": "anonymized_only",
    "blocked_note_ids": [],
    "rag_exclude_note_ids": [],
}


def _document(**overrides):
    fields = dict(
        document_id="SYN-001",
        document_type="projects",
        title="Synthetic title",
        body="Synthetic body.",
        source="fixture",
        visibility="public",
        verified=True,
        review_status="source_reviewed",
        approval="approved_2026-01-01",
        verification_scope="fixture",
        retrieval_policy="rag",
    )
    fields.update(overrides)
    return build_knowledge_document(**fields)


class Rows:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows

    def __iter__(self):
        return iter(self._rows)


def _empty() -> dict:
    return {
        "notes": {},
        "chunks": {},
        "documents": {},
        "semantic": {},
        "management_relations": {},
        "revisions": {},
        "display": {},
        "vector_index": True,
    }


def _apply(state: dict, query: str, params: dict) -> Rows:
    if "knowledge-fingerprint" in query:
        return Rows(
            [
                {"id": note_id, "embedding_input_hash": note.get("embedding_input_hash")}
                for note_id, note in sorted(state["notes"].items())
            ]
        )
    if "knowledge-revision" in query:
        found = state["revisions"].get(params["id"])
        if not found:
            return Rows([{"revision": None, "embedding_input_hash": None}])
        return Rows([found])
    if "knowledge-merge-document" in query:
        state["documents"][params["id"]] = dict(params)
        return Rows([])
    if "knowledge-merge-note" in query:
        state["notes"][params["id"]] = dict(params)
        return Rows([])
    if "knowledge-delete-stale-chunks" in query:
        state["chunks"] = {
            chunk_id: chunk
            for chunk_id, chunk in state["chunks"].items()
            if not (chunk.get("note_id") == params["id"] and chunk_id != params["keep_id"])
        }
        return Rows([])
    if "knowledge-merge-chunk" in query:
        stored = dict(params)
        stored["note_id"] = params["id"]
        state["chunks"][params["chunk_id"]] = stored
        return Rows([])
    if "knowledge-remove-search" in query:
        note_id = params["id"]
        state["notes"].pop(note_id, None)
        state["chunks"] = {
            chunk_id: chunk
            for chunk_id, chunk in state["chunks"].items()
            if chunk.get("note_id") != note_id
        }
        state["semantic"] = {
            key: relation
            for key, relation in state["semantic"].items()
            if relation.get("source_id") != note_id and relation.get("target_id") != note_id
        }
        return Rows([])
    if "knowledge-remove-management" in query:
        state["documents"].pop(params["id"], None)
        return Rows([])
    if "knowledge-merge-display" in query:
        state["display"][params["id"]] = {"id": params["id"], "body": None}
        return Rows([])
    if "knowledge-delete-semantic" in query:
        scope = set(params["scope"])
        keep = set(params["keep"])
        state["semantic"] = {
            key: relation
            for key, relation in state["semantic"].items()
            if not (
                relation.get("source_id") in scope
                and relation.get("target_id") in scope
                and key not in keep
            )
        }
        return Rows([])
    if "knowledge-merge-semantic" in query:
        state["semantic"][params["relation_key"]] = dict(params)
        return Rows([])
    if "knowledge-delete-management-relation" in query:
        scope = set(params["scope"])
        keep = set(params["keep"])
        state["management_relations"] = {
            key: relation
            for key, relation in state["management_relations"].items()
            if not (
                relation.get("source_id") in scope
                and relation.get("target_id") in scope
                and key not in keep
            )
        }
        return Rows([])
    if "knowledge-merge-management-relation" in query:
        state["management_relations"][params["relation_key"]] = dict(params)
        return Rows([])
    if "knowledge-merge-revision" in query:
        state["revisions"][params["id"]] = {
            "revision": params["revision"],
            "embedding_input_hash": params["embedding_input_hash"],
        }
        return Rows([])
    if "knowledge-verify-withheld" in query:
        return Rows(
            [{"id": note_id, "has_note": note_id in state["notes"]} for note_id in params["withheld"]]
        )
    if "knowledge-verify-index" in query:
        if state["vector_index"]:
            return Rows([{"name": "portfolio_chunk_embedding", "type": "VECTOR", "state": "ONLINE"}])
        return Rows([])
    if "knowledge-verify" in query:
        rows = []
        for note_id in params["published"]:
            chunks = [
                chunk
                for chunk in state["chunks"].values()
                if chunk.get("note_id") == note_id or chunk.get("id") == note_id
            ]
            rows.append(
                {
                    "id": note_id,
                    "has_note": note_id in state["notes"],
                    "chunk_count": len(chunks),
                }
            )
        return Rows(rows)
    raise AssertionError(query.split("\n", 1)[0])


class FakeTx:
    def __init__(self, state: dict, fail_after: int | None) -> None:
        self.state = state
        self.fail_after = fail_after
        self.ops = 0

    def run(self, query: str, **params):
        self.ops += 1
        if self.fail_after is not None and self.ops >= self.fail_after:
            raise RuntimeError("tx_failed")
        return _apply(self.state, query, params)


class FakeSession:
    def __init__(self, state: dict) -> None:
        self.state = state
        self.schema: list[str] = []
        self.fail_after: int | None = None

    def run(self, query: str, **_params):
        self.schema.append(query)
        return Rows([])

    def execute_write(self, work):
        staged = copy.deepcopy(self.state)
        result = work(FakeTx(staged, self.fail_after))
        self.state.clear()
        self.state.update(staged)
        return result

    def execute_read(self, work):
        return work(FakeTx(self.state, None))


def _fingerprint(state: dict) -> str:
    return db_fingerprint(
        [
            {"id": note_id, "embedding_input_hash": note.get("embedding_input_hash")}
            for note_id, note in state["notes"].items()
        ]
    )


def _actions():
    first = _document(body="경력 요약\n생년월일: 1900-01-01\n이후 문장")
    second = _document(document_id="SYN-002", body="Second body.")
    relation = build_relation(
        source_id="SYN-001",
        relation_type="RELATED_TO",
        target_id="SYN-002",
        status="source_reviewed",
        basis="explicit",
    )
    old = build_relation(
        source_id="SYN-001",
        relation_type="ELABORATES",
        target_id="SYN-002",
        status="source_reviewed",
        basis="previous",
    )
    documents = [first, second]
    records, _stored = review_corpus(documents, [relation], POLICY)
    notes = [
        ProjectionNote(note_id=document.id, chunk_count=1, embedding_model=MODEL_ID, embedding_dim=1024)
        for document in documents
    ]
    manifest = ApprovedMigrationManifest(
        source_fingerprint=source_fingerprint(documents, [relation]),
        projection_fingerprint=projection_fingerprint(notes),
        selections=[
            ReviewSelection(
                document_id=record.document_id,
                accepted_decisions=list(record.required_decisions),
            )
            for record in records
        ],
    )
    actions = prepare_migration_actions(
        OfflineStore(),
        documents,
        [relation],
        records,
        manifest,
        source_fingerprint=manifest.source_fingerprint,
        projection_fingerprint=manifest.projection_fingerprint,
        reuse=[],
        embedder=lambda document_id: [float(len(document_id))],
    )
    return actions, old


def _apply_repo(session: FakeSession, actions: dict, fingerprint: str):
    return Neo4jMigrationRepository().apply(
        session,
        actions,
        permit_live=True,
        expected_db_fingerprint=fingerprint,
        embedding_model=MODEL_ID,
        embedding_revision="5617a9f61b028005a4858fdac845db406aefb181",
        embedding_dimension=1024,
    )


def test_repository_merges_incrementally_and_refuses_without_permission():
    actions, old = _actions()
    state = _empty()
    state["notes"]["SYN-KEEP"] = {"id": "SYN-KEEP", "embedding_input_hash": "keep"}
    state["chunks"]["SYN-001::chunk-1"] = {
        "id": "SYN-001::chunk-1",
        "note_id": "SYN-001",
        "text": "stale",
    }
    state["semantic"][old.relation_key] = {
        "source_id": "SYN-001",
        "target_id": "SYN-002",
        "relation_key": old.relation_key,
    }
    session = FakeSession(state)
    with pytest.raises(MigrationApplyDisabled, match="live_migration_not_permitted"):
        Neo4jMigrationRepository().apply(
            session,
            actions,
            permit_live=False,
            expected_db_fingerprint=_fingerprint(state),
            embedding_model=MODEL_ID,
            embedding_revision="5617a9f61b028005a4858fdac845db406aefb181",
            embedding_dimension=1024,
        )
    assert session.schema == []
    result = _apply_repo(session, actions, _fingerprint(state))
    assert result["verified"] is True
    assert "SYN-KEEP" in session.state["notes"]
    assert "SYN-001::chunk-1" not in session.state["chunks"]
    assert "SYN-001::chunk-0" in session.state["chunks"]
    assert old.relation_key not in session.state["semantic"]
    assert any(key.endswith("|RELATED_TO|SYN-002") for key in session.state["semantic"])
    assert "생년월일" not in session.state["documents"]["SYN-001"]["stored_body"]
    assert session.state["documents"]["SYN-001"]["body_redacted"] is True
    assert session.schema
    _apply_repo(session, actions, _fingerprint(session.state))
    owned = [
        key for key, chunk in session.state["chunks"].items() if chunk.get("note_id") == "SYN-001"
    ]
    assert owned == ["SYN-001::chunk-0"]
    text = Path(__file__).parents[1].joinpath("app/knowledge/neo4j_repository.py").read_text(encoding="utf-8")
    assert "MATCH (n) DETACH DELETE" not in text


def test_transaction_failure_and_drift_keep_existing_notes():
    actions, _old = _actions()
    state = _empty()
    state["notes"]["SYN-KEEP"] = {
        "id": "SYN-KEEP",
        "text": "unchanged",
        "embedding_input_hash": "keep",
    }
    session = FakeSession(state)
    drifted = FakeSession(copy.deepcopy(state))
    with pytest.raises(MigrationApplyDisabled, match="projection_drift"):
        _apply_repo(drifted, actions, "0" * 64)
    assert drifted.state["notes"]["SYN-KEEP"]["text"] == "unchanged"
    assert "SYN-001" not in drifted.state["notes"]
    session.fail_after = 2
    with pytest.raises(RuntimeError, match="tx_failed"):
        _apply_repo(session, actions, _fingerprint(state))
    assert list(session.state["notes"]) == ["SYN-KEEP"]
    session.fail_after = None
    session.state["vector_index"] = False
    with pytest.raises(MigrationVerificationError) as caught:
        _apply_repo(session, actions, _fingerprint(state))
    assert caught.value.committed is True
    assert "SYN-KEEP" in session.state["notes"]


def test_scoped_restore_leaves_notes_outside_the_backup():
    state = _empty()
    state["notes"]["SYN-KEEP"] = {"id": "SYN-KEEP", "text": "keep"}
    state["notes"]["SYN-001"] = {"id": "SYN-001", "text": "mutated"}
    state["chunks"]["SYN-001::chunk-9"] = {
        "id": "SYN-001::chunk-9",
        "note_id": "SYN-001",
        "text": "old",
    }
    session = FakeSession(state)
    with pytest.raises(MigrationApplyDisabled, match="live_restore_disabled"):
        restore_scoped(
            session,
            {"notes": {}, "chunks": {}},
            permit_live=False,
            scope_note_ids=["SYN-001"],
        )
    restore_scoped(
        session,
        {
            "notes": {
                "SYN-001": {
                    "id": "SYN-001",
                    "title": "Synthetic",
                    "text": "restored",
                    "embedding_input_hash": "abc",
                }
            },
            "chunks": {
                "SYN-001::chunk-0": {
                    "id": "SYN-001::chunk-0",
                    "note_id": "SYN-001",
                    "text": "restored",
                    "embedding": [0.2],
                }
            },
            "semantic_relationships": {},
        },
        permit_live=True,
        scope_note_ids=["SYN-001"],
    )
    assert session.state["notes"]["SYN-KEEP"]["text"] == "keep"
    assert session.state["notes"]["SYN-001"]["text"] == "restored"
    assert "SYN-001::chunk-9" not in session.state["chunks"]
    assert session.state["chunks"]["SYN-001::chunk-0"]["embedding"] == [0.2]
