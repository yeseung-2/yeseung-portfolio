"""Neo4j source transactions against an in-process double.

The double is not the operational database. A passing test here is not a
live Aura write.
"""

from __future__ import annotations

import copy
import json

from fastapi.testclient import TestClient

from app.knowledge.models import DocumentRevision, build_knowledge_document, build_relation
from app.knowledge.neo4j_persistent import (
    Neo4jPersistentSource,
    apply_confirmed_source_transfer,
)
from app.knowledge.review_service import ReviewProgressEntry
from app.knowledge.source_store import SourceStorageError, stand_in_embedder
from app.main import app

_POLICY = {
    "approved_date": "2026-01-01",
    "approved_categories": ["프로젝트 상세 내용"],
    "third_party_handling": "anonymized_only",
    "default": "private",
    "unverified": "exclude_from_rag",
    "allowed_relation_status": "source_reviewed",
}


def _fields(document_id: str = "PRJ-001", **overrides) -> dict:
    payload = {
        "id": document_id,
        "type": "projects",
        "title": "Synthetic project",
        "body": "Uses Python for a synthetic project.",
        "source": ["fixture"],
        "verification_scope": "fixture scope",
        "publication_categories": ["프로젝트 상세 내용"],
        "review_status": "source_reviewed",
        "visibility": "public",
        "verified": True,
        "approval": "approved_2026-01-01",
        "retrieval_policy": "rag",
        "third_party": "anonymized",
        "disposition": "approve",
    }
    payload.update(overrides)
    return payload


class _Graph:
    def __init__(self) -> None:
        self.documents: dict[str, dict] = {}
        self.relations: dict[str, dict] = {}
        self.projects: dict[str, dict] = {}
        self.excluded: list[str] | None = None
        self.notes: dict[str, dict] = {}
        self.chunks: dict[str, dict] = {}
        self.semantic: dict[str, dict] = {}
        self.queries: list[str] = []
        self.epoch = 0

    def export(self) -> dict:
        return copy.deepcopy(
            {
                "documents": self.documents,
                "relations": self.relations,
                "projects": self.projects,
                "excluded": self.excluded,
                "notes": self.notes,
                "chunks": self.chunks,
                "semantic": self.semantic,
            }
        )

    def restore(self, payload: dict) -> None:
        self.documents = payload["documents"]
        self.relations = payload["relations"]
        self.projects = payload["projects"]
        self.excluded = payload["excluded"]
        self.notes = payload["notes"]
        self.chunks = payload["chunks"]
        self.semantic = payload["semantic"]


class _Tx:
    def __init__(self, graph: _Graph) -> None:
        self.graph = graph
        self.base = graph.export()
        self.epoch = graph.epoch
        self.done = False

    def run(self, query: str, params: dict | None = None):
        self.graph.queries.append(query)
        return _Result(_apply(self.graph, query, params or {}))

    def commit(self) -> None:
        self.graph.epoch += 1
        self.done = True

    def rollback(self) -> None:
        if not self.done and self.graph.epoch == self.epoch:
            self.graph.restore(self.base)
        self.done = True

    def close(self) -> None:
        return None


class _Result:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows

    def __iter__(self):
        return iter(self._rows)


class _Session:
    def __init__(self, graph: _Graph) -> None:
        self.graph = graph

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def begin_transaction(self) -> _Tx:
        return _Tx(self.graph)


class _Driver:
    def __init__(self, graph: _Graph | None = None) -> None:
        self.graph = graph or _Graph()

    def session(self) -> _Session:
        return _Session(self.graph)


def _apply(graph: _Graph, query: str, params: dict) -> list[dict]:
    if "source-load-documents" in query:
        return [
            {"id": key, "storage_version": value["storage_version"], "state_json": value["state_json"]}
            for key, value in sorted(graph.documents.items())
        ]
    if "source-load-relations" in query:
        return list(graph.relations.values())
    if "source-load-projects" in query:
        return [
            {"id": key, "storage_version": value["storage_version"], "payload_json": value["payload_json"]}
            for key, value in graph.projects.items()
        ]
    if "source-load-exclusions" in query:
        if graph.excluded is None:
            return []
        return [{"excluded_ids": list(graph.excluded)}]
    if "source-load-managed-notes" in query:
        rows = []
        for note in graph.notes.values():
            if note.get("managed") is not True:
                continue
            chunks = [item for item in graph.chunks.values() if item.get("note_id") == note["id"]]
            if not chunks:
                rows.append({**note, "chunk_id": None, "text": None, "embedding": None, "chunk_hash": None})
                continue
            for chunk in chunks:
                rows.append(
                    {
                        "id": note["id"],
                        "title": note["title"],
                        "embedding_input_hash": note["embedding_input_hash"],
                        "chunk_id": chunk["id"],
                        "text": chunk["text"],
                        "embedding": chunk["embedding"],
                        "embedding_model": chunk["embedding_model"],
                        "embedding_revision": chunk["embedding_revision"],
                        "chunk_hash": chunk["embedding_input_hash"],
                    }
                )
        return rows
    if "source-load-managed-semantic" in query:
        return list(graph.semantic.values())
    if "source-save-document" in query:
        current = graph.documents.get(params["id"])
        expected = params["expected"]
        if current is None:
            if expected not in (None, 0):
                return []
            version = 1
        elif current["storage_version"] != expected:
            return []
        else:
            version = expected + 1
        graph.documents[params["id"]] = {
            "storage_version": version,
            "state_json": params["state_json"],
            "body": params["body"],
            "recovery_status": None if current is None else current.get("recovery_status"),
        }
        return [{"id": params["id"], "storage_version": version}]
    if "source-delete-document-relations" in query:
        graph.relations = {
            key: value
            for key, value in graph.relations.items()
            if value["source_id"] != params["id"] and value["target_id"] != params["id"]
        }
        return []
    if "source-save-relation" in query:
        graph.relations[params["relation_key"]] = {
            "relation_key": params["relation_key"],
            "layer": params["layer"],
            "payload_json": params["payload_json"],
            "source_id": params["source_id"],
            "target_id": params["target_id"],
        }
        return []
    if "source-save-project" in query:
        graph.projects[params["id"]] = {
            "storage_version": 1 if params["expected"] in (None, 0) else params["expected"] + 1,
            "payload_json": params["payload_json"],
        }
        return [{"id": params["id"]}]
    if "source-save-exclusions" in query:
        graph.excluded = list(params["excluded_ids"])
        return []
    if "source-read-note-guard" in query:
        note = graph.notes.get(params["id"])
        if note is None:
            return []
        return [{"managed": note.get("managed")}]
    if "source-merge-managed-note" in query:
        graph.notes[params["id"]] = {
            "id": params["id"],
            "title": params["title"],
            "embedding_input_hash": params["embedding_input_hash"],
            "managed": True,
            "text": params["text"],
            "visibility": params["visibility"],
            "verified": params["verified"],
            "source": params["source"],
        }
        return []
    if "source-load-note-ids" in query:
        return [{"id": key} for key in graph.notes]
    if "source-merge-managed-chunk" in query:
        graph.chunks[params["chunk_id"]] = {
            "id": params["chunk_id"],
            "note_id": params["id"],
            "text": params["text"],
            "embedding": list(params["embedding"]),
            "embedding_model": params["embedding_model"],
            "embedding_revision": params["embedding_revision"],
            "embedding_input_hash": params["embedding_input_hash"],
        }
        return []
    if "source-delete-stale-managed-chunks" in query:
        graph.chunks = {
            key: value
            for key, value in graph.chunks.items()
            if value.get("note_id") != params["id"] or key == params["keep_id"]
        }
        return []
    if "source-remove-managed-search" in query:
        note = graph.notes.get(params["id"])
        if note and note.get("managed") is True:
            graph.notes.pop(params["id"], None)
            graph.chunks = {
                key: value for key, value in graph.chunks.items() if value.get("note_id") != params["id"]
            }
        return []
    if "source-delete-managed-semantic" in query:
        graph.semantic = {
            key: value
            for key, value in graph.semantic.items()
            if params["id"] not in {value.get("source_id"), value.get("target_id")}
        }
        return []
    if "source-merge-managed-semantic" in query:
        graph.semantic[params["relation_key"]] = {
            "source_id": params["source_id"],
            "target_id": params["target_id"],
            "relation_type": query.split("MERGE (a)-[r:")[1].split("]")[0],
            "relation_key": params["relation_key"],
        }
        return []
    if "source-load-legacy-note" in query:
        note = graph.notes.get(params["id"])
        if note is None:
            return []
        chunks = [item for item in graph.chunks.values() if item.get("note_id") == note["id"]]
        if not chunks:
            return [
                {
                    "note_id": note["id"],
                    "managed": note.get("managed") is True,
                    "title": note.get("title"),
                    "chunk_id": None,
                    "text": None,
                    "embedding": None,
                    "embedding_model": None,
                    "embedding_revision": None,
                    "embedding_input_hash": None,
                }
            ]
        return [
            {
                "note_id": note["id"],
                "managed": note.get("managed") is True,
                "title": note.get("title"),
                "chunk_id": chunk["id"],
                "text": chunk.get("text"),
                "embedding": chunk.get("embedding"),
                "embedding_model": chunk.get("embedding_model"),
                "embedding_revision": chunk.get("embedding_revision"),
                "embedding_input_hash": chunk.get("embedding_input_hash"),
            }
            for chunk in chunks
        ]
    if "source-load-legacy-semantic" in query:
        return [
            item
            for item in graph.semantic.values()
            if params["id"] in {item.get("source_id"), item.get("target_id")}
        ]
    if "source-adopt-managed-note" in query:
        note = graph.notes.get(params["id"])
        if note is not None:
            note["managed"] = True
            note["embedding_input_hash"] = params["embedding_input_hash"]
        return []
    if "source-adopt-managed-chunk" in query:
        for chunk in graph.chunks.values():
            if chunk.get("note_id") == params["id"]:
                chunk["managed"] = True
                chunk["embedding_input_hash"] = params["embedding_input_hash"]
        return []
    if "source-mark-recovery" in query:
        current = graph.documents.get(params["id"])
        if current is None or current["storage_version"] != params["expected"]:
            return []
        current["recovery_status"] = params["status"]
        return [{"id": params["id"]}]
    raise AssertionError(query.split("\n", 2)[1])


def _store(driver: _Driver) -> Neo4jPersistentSource:
    store = Neo4jPersistentSource(driver)
    store.policy = _POLICY
    store.embedding_model = "BAAI/bge-m3"
    store.embedding_revision = "5617a9f61b028005a4858fdac845db406aefb181"
    store.expected_dim = 1024
    return store


def _vector(_text: str) -> list[float]:
    return [1.0, *([0.0] * 1023)]


def test_document_survives_a_new_repository_on_the_same_driver():
    driver = _Driver()
    first = _store(driver)
    created = first.create_document(_fields())
    assert created["id"] == "PRJ-001"
    second = _store(driver)
    assert second.get_document("PRJ-001")["title"] == "Synthetic project"
    allocated = second.create_document(_fields(id=None, title="Second"))
    assert allocated["id"] == "PRJ-002"


def test_disconnected_operational_mode_does_not_save(monkeypatch):
    monkeypatch.setenv("KNOWLEDGE_RUNTIME", "operational")
    monkeypatch.setenv("KNOWLEDGE_CONTENT_BACKEND", "published")
    monkeypatch.delenv("KNOWLEDGE_SOURCE_BACKEND", raising=False)
    monkeypatch.delenv("KNOWLEDGE_VAULT_PATH", raising=False)
    from app.knowledge.source_store import get_memory_repository, get_source_repository, reset_source_repository

    reset_source_repository()
    repository = get_source_repository()
    try:
        repository.create_document(_fields())
    except SourceStorageError as exc:
        assert exc.code == "neo4j_unavailable"
    else:
        raise AssertionError("operational mode saved without Neo4j")
    assert "PRJ-001" not in get_memory_repository().documents
    client = TestClient(app)
    assert client.get("/api/v1/public/projects").status_code == 503


def test_stand_in_embedder_is_rejected_and_draft_does_not_embed():
    driver = _Driver()
    store = _store(driver)
    store.create_document(_fields())
    try:
        store.publish("PRJ-001", embedder=stand_in_embedder, embedding_model="stand-in", embedding_revision="x", expected_dim=8)
    except SourceStorageError as exc:
        assert exc.code == "stand_in_embedding_blocked"
    else:
        raise AssertionError("stand-in embedder was accepted")
    assert not any("source-merge-managed-note" in query for query in driver.graph.queries)
    saved = store.save_draft("PRJ-001", _fields(title="Draft only"))
    assert saved["published"] is False
    assert store.published_documents() == []


def test_publish_writes_only_a_managed_note_and_unpublish_removes_it():
    driver = _Driver()
    store = _store(driver)
    store.create_document(_fields())
    result = store.publish(
        "PRJ-001",
        embedder=_vector,
        embedding_model="BAAI/bge-m3",
        embedding_revision="5617a9f61b028005a4858fdac845db406aefb181",
        expected_dim=1024,
        weights_loaded=True,
    )
    assert result["embedded"] is True
    assert result["weights_loaded"] is True
    assert driver.graph.notes["PRJ-001"]["managed"] is True
    assert len(driver.graph.chunks["PRJ-001::chunk-0"]["embedding"]) == 1024
    store.unpublish("PRJ-001")
    assert "PRJ-001" not in driver.graph.notes
    assert store.published_documents() == []


def test_existing_unmanaged_note_is_not_replaced():
    driver = _Driver()
    store = _store(driver)
    store.create_document(_fields())
    driver.graph.notes["PRJ-001"] = {"id": "PRJ-001", "managed": False, "title": "legacy", "embedding_input_hash": "kept"}
    try:
        store.publish(
            "PRJ-001",
            embedder=_vector,
            embedding_model="BAAI/bge-m3",
            embedding_revision="5617a9f61b028005a4858fdac845db406aefb181",
            expected_dim=1024,
        )
    except SourceStorageError as exc:
        assert exc.code == "existing_retrieval_note_protected"
    else:
        raise AssertionError("legacy note was overwritten")
    assert driver.graph.notes["PRJ-001"]["managed"] is False
    assert store.get_document("PRJ-001")["published"] is False


def test_concurrent_save_keeps_the_committed_edit():
    driver = _Driver()
    store = _store(driver)
    store.create_document(_fields())

    def other_edit() -> None:
        _store(driver).save_draft("PRJ-001", _fields(title="Committed edit"))

    store.before_write = other_edit
    try:
        store.save_draft("PRJ-001", _fields(title="Lost edit"))
    except SourceStorageError as exc:
        assert exc.code == "version_conflict"
    else:
        raise AssertionError("conflicting write succeeded")
    assert store.get_document("PRJ-001")["title"] == "Committed edit"


def test_failed_write_rolls_back():
    driver = _Driver()
    store = _store(driver)
    store.fail_persist = True
    try:
        store.create_document(_fields())
    except SourceStorageError as exc:
        assert exc.code == "injected_write_failure"
    else:
        raise AssertionError("failed write was reported as saved")
    assert driver.graph.documents == {}


def test_source_transfer_is_idempotent_and_skips_excluded_bodies():
    driver = _Driver()
    held = ReviewProgressEntry(document_id="ACT-002", disposition="hold", accepted_decisions=[])
    documents = [
        build_knowledge_document(
            document_id="PRJ-001",
            document_type="projects",
            title="Eligible",
            body="Eligible synthetic body",
            visibility="public",
            review_status="source_reviewed",
            retrieval_policy="rag",
            approval="legacy-approval",
        ),
        build_knowledge_document(
            document_id="ACT-002",
            document_type="activities",
            title="Held",
            body="Held synthetic body",
            visibility="public",
            review_status="review_pending",
            retrieval_policy="rag",
        ),
        build_knowledge_document(
            document_id="PRIVATE-001",
            document_type="projects",
            title="Private",
            body="Private synthetic body",
            visibility="private",
            retrieval_policy="excluded",
        ),
    ]
    relations = [
        build_relation(
            source_id="PRJ-001",
            relation_type="RELATED_TO",
            target_id="ACT-002",
            status="source_reviewed",
            basis="approved-basis",
        ),
        build_relation(
            source_id="PRIVATE-001",
            relation_type="RELATED_TO",
            target_id="PRJ-001",
            status="source_reviewed",
            basis="excluded-basis",
        ),
    ]
    try:
        apply_confirmed_source_transfer(driver, documents, relations, {"ACT-002": held}, confirm=False)
    except SourceStorageError as exc:
        assert exc.code == "source_transfer_not_confirmed"
    else:
        raise AssertionError("unconfirmed transfer wrote")
    first = apply_confirmed_source_transfer(driver, documents, relations, {"ACT-002": held}, confirm=True)
    assert first["writes_executed"] == 3
    assert first["publication_applied"] == 0
    assert first["retrieval_modified"] is False
    assert "PRIVATE-001" in first["excluded_ids"]
    second = apply_confirmed_source_transfer(driver, documents, relations, {"ACT-002": held}, confirm=True)
    assert second["writes_executed"] == 0
    assert second["fingerprint_before"] == second["fingerprint_after"]
    stored = _store(driver)
    assert stored.get_document("PRJ-001")["published"] is False
    assert stored.get_document("ACT-002")["disposition"] == "hold"
    assert stored.published_documents() == []
    blob = str(driver.graph.documents) + str(driver.graph.excluded) + str(driver.graph.relations)
    assert "Private synthetic body" not in blob
    assert "excluded-basis" not in blob
    assert "approved-basis" in str(driver.graph.relations)
    writes = [
        query
        for query in driver.graph.queries
        if "source-merge-managed" in query or "source-remove-managed" in query or "source-delete-stale" in query
    ]
    assert writes == []
    revision = DocumentRevision.model_validate(
        json.loads(driver.graph.documents["PRJ-001"]["state_json"])["revisions"][0]
    )
    assert revision.published is False


def test_post_commit_verification_failure_is_not_success_and_records_recovery():
    driver = _Driver()
    store = _store(driver)
    store.create_document(_fields())
    store.fail_post_commit = True
    try:
        store.publish(
            "PRJ-001",
            embedder=_vector,
            embedding_model="BAAI/bge-m3",
            embedding_revision="5617a9f61b028005a4858fdac845db406aefb181",
            expected_dim=1024,
        )
    except SourceStorageError as exc:
        assert exc.code == "publish_committed_verification_failed"
    else:
        raise AssertionError("post-commit failure was returned as success")
    assert driver.graph.documents["PRJ-001"]["recovery_status"] == "verification_failed"


def test_operational_runtime_disables_local_admin_by_default(monkeypatch):
    monkeypatch.setenv("KNOWLEDGE_RUNTIME", "operational")
    monkeypatch.delenv("LOCAL_ADMIN_ENABLED", raising=False)
    client = TestClient(app, client=("127.0.0.1", 50000))
    assert client.get("/local-admin/review/documents").status_code == 404


def test_operational_mode_ignores_global_retrieval_overwrite(monkeypatch):
    from app.knowledge.neo4j_persistent import overwrite_existing_notes

    monkeypatch.setenv("KNOWLEDGE_RUNTIME", "operational")
    monkeypatch.setenv("KNOWLEDGE_ALLOW_RETRIEVAL_OVERWRITE", "1")
    assert overwrite_existing_notes() is False


def test_link_adopts_one_matching_note_without_publishing_or_rewriting_the_vector():
    from app.knowledge.hashing import embedding_input_text
    from app.knowledge.retrieval_link import REQUIRED_LINK_CHECKS
    from app.knowledge.sanitizer import sanitize_retrieval_body

    driver = _Driver()
    store = _store(driver)
    store.create_document(_fields())
    document = store.get_document("PRJ-001")
    sanitized, _codes = sanitize_retrieval_body(document["body"])
    text = embedding_input_text(document["title"], sanitized)
    vector = [0.25, 0.5]
    driver.graph.notes["PRJ-001"] = {
        "id": "PRJ-001",
        "managed": False,
        "title": document["title"],
        "embedding_input_hash": "legacy",
    }
    driver.graph.chunks["PRJ-001::chunk-0"] = {
        "id": "PRJ-001::chunk-0",
        "note_id": "PRJ-001",
        "text": text,
        "embedding": list(vector),
        "embedding_model": "BAAI/bge-m3",
        "embedding_revision": "5617a9f61b028005a4858fdac845db406aefb181",
        "embedding_input_hash": "legacy",
    }
    try:
        store.link_existing_retrieval("PRJ-001", confirm_checks=["source_id"])
    except SourceStorageError as exc:
        assert exc.code == "link_verification_failed"
    else:
        raise AssertionError("partial approval linked a note")
    assert driver.graph.notes["PRJ-001"]["managed"] is False
    result = store.link_existing_retrieval("PRJ-001", confirm_checks=sorted(REQUIRED_LINK_CHECKS))
    assert result["published"] is False
    assert result["embedded"] is False
    assert driver.graph.notes["PRJ-001"]["managed"] is True
    assert driver.graph.chunks["PRJ-001::chunk-0"]["embedding"] == vector
    assert store.get_document("PRJ-001")["published"] is False
    calls = []
    store.create_document(_fields(id="PRJ-009", title="Other", body="Other synthetic body."))
    other = store.get_document("PRJ-009")
    other_text = embedding_input_text(other["title"], sanitize_retrieval_body(other["body"])[0])
    driver.graph.notes["PRJ-009"] = {"id": "PRJ-009", "managed": False, "title": other["title"]}
    driver.graph.chunks["PRJ-009::chunk-0"] = {
        "id": "PRJ-009::chunk-0",
        "note_id": "PRJ-009",
        "text": other_text,
        "embedding": [0.1],
        "embedding_model": "BAAI/bge-m3",
        "embedding_revision": "not-the-local-revision",
        "embedding_input_hash": "legacy",
    }

    def embedder(value: str) -> list[float]:
        calls.append(value)
        return [0.3, *([0.0] * 1023)]

    reembedded = store.link_existing_retrieval(
        "PRJ-009",
        confirm_checks=sorted(REQUIRED_LINK_CHECKS),
        embedder=embedder,
    )
    assert reembedded["embedded"] is True
    assert calls
    assert driver.graph.notes["PRJ-009"]["managed"] is True
    assert store.published_documents() == []


_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"


def _legacy(driver: _Driver, document: dict, *, revision: str = "BAAI/bge-m3") -> None:
    from app.knowledge.sanitizer import retrieval_text

    document_id = document["id"]
    driver.graph.notes[document_id] = {
        "id": document_id,
        "managed": False,
        "title": document["title"],
        "embedding_input_hash": None,
    }
    driver.graph.chunks[f"{document_id}::chunk-0"] = {
        "id": f"{document_id}::chunk-0",
        "note_id": document_id,
        "text": retrieval_text(document["title"], document["body"]),
        "embedding": [0.1],
        "embedding_model": "BAAI/bge-m3",
        "embedding_revision": revision,
        "embedding_input_hash": None,
    }


def _edge(driver: _Driver, source_id: str, target_id: str) -> None:
    driver.graph.semantic[f"{source_id}>{target_id}"] = {
        "source_id": source_id,
        "target_id": target_id,
        "relation_type": "RELATED_TO",
        "relation_key": None,
    }


def _link(store: Neo4jPersistentSource, document_id: str = "PRJ-001") -> dict:
    from app.knowledge.retrieval_link import REQUIRED_LINK_CHECKS

    return store.link_existing_retrieval(
        document_id, confirm_checks=sorted(REQUIRED_LINK_CHECKS), embedder=_vector
    )


def _code(call) -> tuple[str, list[str]]:
    try:
        call()
    except SourceStorageError as exc:
        return exc.code, exc.details
    raise AssertionError("expected a storage error")


def test_link_requires_an_explicitly_approved_document():
    for change, reason in (
        ({"publication_categories": []}, "publication_categories_missing"),
        ({"third_party": None}, "third_party_attestation_missing"),
        ({"disposition": "hold"}, "disposition_not_approved"),
        ({"disposition": None}, "disposition_not_approved"),
    ):
        driver = _Driver()
        store = _store(driver)
        _legacy(driver, store.create_document(_fields(**change)))
        code, details = _code(lambda: _link(store))
        assert code == "link_verification_failed"
        assert reason in details
        assert driver.graph.notes["PRJ-001"]["managed"] is False


def test_link_compares_incoming_relations_and_ignores_excluded_endpoints():
    driver = _Driver()
    store = _store(driver)
    _legacy(driver, store.create_document(_fields()))
    _legacy(driver, store.create_document(_fields(id="PRJ-002", title="Other")))
    driver.graph.notes["PRO-001"] = {"id": "PRO-001", "managed": False}
    store.add_relation(
        "PRJ-002",
        {"target_id": "PRJ-001", "relation_type": "RELATED_TO", "direction": "outgoing", "basis": "fixture"},
    )
    _edge(driver, "PRO-001", "PRJ-001")
    missing = store.assess_existing_retrieval("PRJ-001")
    assert "relation_mismatch" in missing["reasons"]
    _edge(driver, "PRJ-002", "PRJ-001")
    matched = store.assess_existing_retrieval("PRJ-001")
    assert matched["ok"] is True
    assert matched["relations"]["matched"] == 1
    assert matched["relations"]["not_adopted"] == 1


def test_link_then_publish_embeds_once_and_hands_the_note_to_management():
    driver = _Driver()
    store = _store(driver)
    created = store.create_document(_fields(body="Uses Python.\n\n## 연결 노트\n- [[PRJ-002]]"))
    _legacy(driver, created)
    other = store.create_document(_fields(id="PRJ-002", title="Other"))
    _legacy(driver, other)
    other_before = copy.deepcopy((driver.graph.notes["PRJ-002"], driver.graph.chunks["PRJ-002::chunk-0"]))
    driver.graph.chunks["PRJ-001::chunk-0"]["text"] = "Unrelated text"
    blocked = store.validate_publication("PRJ-001")
    assert blocked["ok"] is False
    assert "existing_retrieval_note_protected" in blocked["errors"]
    _legacy(driver, created)
    allowed = store.validate_publication("PRJ-001")
    assert allowed["ok"] is True
    assert allowed["links_existing_note"] is True

    linked = _link(store)
    assert linked["embedded"] is True
    assert linked["published"] is False
    chunk = driver.graph.chunks["PRJ-001::chunk-0"]
    assert chunk["embedding_revision"] == _REVISION
    assert "연결 노트" not in chunk["text"]
    assert store.published_chunk_ids_containing("python") == []

    def unexpected(_text: str) -> list[float]:
        raise AssertionError("unchanged text was embedded again")

    published = store.publish(
        "PRJ-001", embedder=unexpected, embedding_model="BAAI/bge-m3", embedding_revision=_REVISION, expected_dim=1024
    )
    assert published["embedded"] is False
    note = driver.graph.notes["PRJ-001"]
    assert (note["visibility"], note["verified"]) == ("public", True)
    assert note["text"] == "Uses Python."
    assert (driver.graph.notes["PRJ-002"], driver.graph.chunks["PRJ-002::chunk-0"]) == other_before


def test_link_accepts_text_edited_after_transfer_and_rejects_unrelated_text():
    driver = _Driver()
    store = _store(driver)
    created = store.create_document(_fields())
    _legacy(driver, created)
    state = json.loads(driver.graph.documents["PRJ-001"]["state_json"])
    state["snapshots"] = [{"revision": 1, "title": created["title"], "body": created["body"]}]
    driver.graph.documents["PRJ-001"]["state_json"] = json.dumps(state)
    store.save_draft("PRJ-001", _fields(body="Edited in the studio."))
    result = _link(store)
    assert "content_changed_since_transfer" in result["reasons"]
    assert driver.graph.chunks["PRJ-001::chunk-0"]["text"].endswith("Edited in the studio.")

    other = _Driver()
    second = _store(other)
    _legacy(other, second.create_document(_fields()))
    other.graph.chunks["PRJ-001::chunk-0"]["text"] = "Unrelated text"
    assert "retrieval_transform_mismatch" in _code(lambda: _link(second))[1]


def test_linked_but_unpublished_neighbor_does_not_block_and_is_not_deleted():
    driver = _Driver()
    store = _store(driver)
    _legacy(driver, store.create_document(_fields()))
    _legacy(driver, store.create_document(_fields(id="PRJ-002", title="Other")))
    store.add_relation(
        "PRJ-001",
        {"target_id": "PRJ-002", "relation_type": "RELATED_TO", "direction": "outgoing", "basis": "fixture"},
    )
    _edge(driver, "PRJ-001", "PRJ-002")
    _link(store, "PRJ-002")
    _link(store, "PRJ-001")
    assert store.publish("PRJ-001", embedder=_vector, embedding_revision=_REVISION)["ok"] is True
    assert _code(lambda: store.unpublish("PRJ-002"))[0] == "document_not_published"
    assert "PRJ-002" in driver.graph.notes


def test_held_document_is_not_published():
    driver = _Driver()
    store = _store(driver)
    store.create_document(_fields(disposition="hold"))
    assert "disposition_hold" in store.validate_publication("PRJ-001")["errors"]
    assert _code(lambda: store.publish("PRJ-001", embedder=_vector))[0] == "publication_rejected"


def test_web_save_keeps_fields_the_editor_does_not_send():
    driver = _Driver()
    document = build_knowledge_document(
        document_id="PRJ-001",
        document_type="projects",
        title="Transferred",
        body="Body",
        source="fixture",
        sensitive_public=True,
        related=["PRJ-009"],
        links=["PRJ-009"],
        extra_metadata={"period": "2026"},
    )
    apply_confirmed_source_transfer(driver, [document], [], confirm=True)
    store = _store(driver)
    store.save_draft("PRJ-001", _fields(title="Edited", sensitive_public=None))
    saved = store._read(lambda mem: mem.documents["PRJ-001"])
    assert saved.title == "Edited"
    assert saved.sensitive_public is True
    assert saved.related == ["PRJ-009"]
    assert saved.links == ["PRJ-009"]
    assert saved.extra_metadata == {"period": "2026"}
    assert saved.source_form == "string"


def test_stale_editor_version_is_refused():
    driver = _Driver()
    store = _store(driver)
    loaded = store.create_document(_fields())
    version = store.get_document("PRJ-001")["storage_version"]
    assert loaded["id"] == "PRJ-001"
    store.save_draft("PRJ-001", _fields(title="First", storage_version=version))
    assert _code(lambda: store.save_draft("PRJ-001", _fields(title="Second", storage_version=version)))[0] == "version_conflict"
    assert store.get_document("PRJ-001")["title"] == "First"


def test_relation_change_only_touches_its_endpoints():
    driver = _Driver()
    store = _store(driver)
    for number in (1, 2, 3, 4):
        store.create_document(_fields(id=f"PRJ-00{number}", title=f"Document {number}"))
    relation = {"relation_type": "RELATED_TO", "direction": "outgoing", "basis": "fixture"}
    store.add_relation("PRJ-001", {**relation, "target_id": "PRJ-002"})
    before = driver.graph.documents["PRJ-001"]["storage_version"]
    store.add_relation("PRJ-003", {**relation, "target_id": "PRJ-004"})
    assert driver.graph.documents["PRJ-001"]["storage_version"] == before
    assert len(store.list_relations()) == 2


def test_database_conflicts_become_storage_errors():
    from neo4j.exceptions import ConstraintError, ServiceUnavailable

    for error, code in (
        (ConstraintError("taken"), "version_conflict"),
        (ServiceUnavailable("down"), "neo4j_unavailable"),
    ):
        store = _store(_Driver())

        def work(_tx, error=error):
            raise error

        assert _code(lambda: store._session_call(work))[0] == code


_EMBED = {"embedding_model": "BAAI/bge-m3", "embedding_revision": _REVISION, "expected_dim": 1024}


def test_batch_publish_takes_over_notes_with_one_embedding_call():
    driver = _Driver()
    store = _store(driver)
    for number in (1, 2):
        _legacy(driver, store.create_document(_fields(id=f"PRJ-00{number}", title=f"Document {number}")))
    store.create_document(_fields(id="PRJ-003", disposition="hold"))
    store.create_document(_fields(id="PRJ-004", disposition=None))
    store.create_document(_fields(id="PRJ-VERIFY-0704F"))
    _edge(driver, "PRJ-001", "PRJ-002")
    relation = {"target_id": "PRJ-002", "direction": "outgoing", "basis": "fixture"}
    store.add_relation("PRJ-001", {**relation, "relation_type": "RELATED_TO"})
    store.add_relation("PRJ-001", {**relation, "relation_type": "ELABORATES", "status": "review_pending"})
    calls: list[list[str]] = []

    def embed_many(texts: list[str]) -> list[list[float]]:
        calls.append(texts)
        return [_vector(text) for text in texts]

    ids = ["PRJ-001", "PRJ-002", "PRJ-003", "PRJ-004", "PRJ-VERIFY-0704F", "PRJ-404"]
    rows = {row["id"]: row for row in store.publish_batch(ids, embed_many=embed_many, **_EMBED)}
    assert [rows[item]["status"] for item in ids] == ["published", "published", "failed", "failed", "failed", "failed"]
    assert [len(call) for call in calls] == [2]
    assert driver.graph.notes["PRJ-001"]["managed"] is True
    assert "PRJ-003" not in driver.graph.notes
    assert [item.relation_type for item in store.published_relation_list()] == ["RELATED_TO"]
    assert store.history_for("PRJ-001")[-1]["linked_existing_note"] is True

    again = store.publish_batch(["PRJ-001", "PRJ-002"], embed_many=embed_many, **_EMBED)
    assert [row["status"] for row in again] == ["unchanged", "unchanged"]
    assert len(calls) == 1


def test_batch_failure_is_isolated_and_can_be_retried():
    driver = _Driver()
    store = _store(driver)
    good = store.create_document(_fields())
    bad = store.create_document(_fields(id="PRJ-002", title="Other"))
    _legacy(driver, good)
    _legacy(driver, bad)
    chunk = driver.graph.chunks["PRJ-002::chunk-0"]
    original, chunk["text"] = chunk["text"], "Unrelated text"
    embed_many = lambda texts: [_vector(text) for text in texts]  # noqa: E731
    rows = store.publish_batch(["PRJ-001", "PRJ-002"], embed_many=embed_many, **_EMBED)
    assert [row["status"] for row in rows] == ["published", "failed"]
    assert "retrieval_transform_mismatch" in rows[1]["errors"]
    assert driver.graph.notes["PRJ-002"]["managed"] is False
    chunk = driver.graph.chunks["PRJ-002::chunk-0"]
    chunk["text"] = original
    retried = store.publish_batch(["PRJ-002"], embed_many=embed_many, **_EMBED)
    assert retried[0]["status"] == "published"


def test_review_changes_only_review_fields_and_does_not_publish():
    driver = _Driver()
    store = _store(driver)
    before = store.create_document(_fields(publication_categories=[], third_party=None, disposition=None))
    row = store.review_rows()[0]
    assert row["ready"] is False
    assert row["batch_blocked"] == "disposition_not_approved"
    store.save_review(
        "PRJ-001",
        {
            "publication_categories": ["프로젝트 상세 내용"],
            "third_party_confirmed": True,
            "disposition": "approve",
            "storage_version": row["storage_version"],
        },
    )
    after = store.get_document("PRJ-001")
    assert (after["title"], after["body"], after["source"]) == (before["title"], before["body"], before["source"])
    assert after["published"] is False
    assert store.review_rows()[0]["ready"] is True


def test_profile_is_displayed_but_never_searchable():
    from app.knowledge.profile_recovery import build_candidate
    from app.knowledge.public_content import build_public_site

    document = build_knowledge_document(
        document_id="PRO-001",
        document_type="profile",
        title="Synthetic Name",
        body="# Synthetic Name\n\nReviewed introduction.\n\n생년월일 2000-01-01\n\n## 연결 노트\n- [[PRIVATE-001]]",
        source=["fixture", "person@example.com"],
        related=["PRIVATE-001"],
        verification_scope="fixture",
        approval="approved_2026-01-01",
    )
    relations = [
        build_relation(source_id="PRO-001", relation_type="RELATED_TO", target_id=target, status="source_reviewed", basis=basis)
        for target, basis in (("PRJ-001", "fixture"), ("PRO-002", "fixture"), ("PRJ-002", "010-1234-5678"))
    ]
    candidate = build_candidate(document, relations)
    encoded = json.dumps(candidate, ensure_ascii=False)
    for secret in ("2000-01-01", "person@example.com", "PRIVATE-001", "PRO-002", "010-1234-5678"):
        assert secret not in encoded
    assert candidate["findings"]["remaining"] == []
    assert len(candidate["relations"]) == 1

    driver = _Driver()
    store = _store(driver)
    store.create_document(_fields())
    driver.graph.notes["PRO-001"] = {"id": "PRO-001", "managed": False, "title": "legacy"}
    fields = _fields(
        id="PRO-001", type="profile", title=candidate["title"], body=candidate["body"], retrieval_policy="display_only"
    )
    store.restore_profile(fields, [build_relation(source_id="PRO-001", relation_type="RELATED_TO", target_id="PRJ-001", status="source_reviewed", basis="fixture")])
    assert len(store.list_relations()) == 1

    def unexpected(_texts):
        raise AssertionError("display-only profile was embedded")

    assert store.publish_batch(["PRO-001"], embed_many=unexpected, **_EMBED)[0]["status"] == "published"
    assert driver.graph.notes["PRO-001"] == {"id": "PRO-001", "managed": False, "title": "legacy"}
    site = build_public_site(
        store.published_documents(), store.published_relation_list(), _POLICY, store.published_progress()
    )
    assert site.profile.summary == "Reviewed introduction."
    assert site.graph.nodes == []

    # The draft profile and its restored relation do not block a neighbour.
    _legacy(driver, store.get_document("PRJ-001"))
    _edge(driver, "PRO-001", "PRJ-001")
    rows = store.publish_batch(["PRJ-001"], embed_many=lambda texts: [_vector(text) for text in texts], **_EMBED)
    assert rows[0]["status"] == "published", rows
    assert store.published_relation_list() == []

