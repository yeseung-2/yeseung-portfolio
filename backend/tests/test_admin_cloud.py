"""Admin auth, source storage, and published projection.

Fixtures are synthetic. The operator vault, review files, and Neo4j are not used.
"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.admin.sessions import hash_password, issue_session, reset_auth_state
from app.knowledge.errors import MigrationApplyDisabled
from app.knowledge.models import build_knowledge_document, build_relation
from app.knowledge.neo4j_source import Neo4jSourceRepository
from app.knowledge.review_service import ReviewProgressEntry
from app.knowledge.source_store import PublishConflict, SourceStorageError, reset_source_repository
from app.knowledge.source_transfer import approved_transfer_blockers, build_source_transfer_plan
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


def _client(monkeypatch) -> TestClient:
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password("test-password-value", n=2**4))
    monkeypatch.setenv("ADMIN_SESSION_SECRET", "s" * 32)
    monkeypatch.setenv("ADMIN_SESSION_TTL_SECONDS", "3600")
    monkeypatch.setenv("KNOWLEDGE_CONTENT_BACKEND", "published")
    monkeypatch.delenv("KNOWLEDGE_SOURCE_BACKEND", raising=False)
    monkeypatch.delenv("KNOWLEDGE_RUNTIME", raising=False)
    monkeypatch.delenv("KNOWLEDGE_NEO4J_TEST_DOUBLE", raising=False)
    monkeypatch.delenv("KNOWLEDGE_VAULT_PATH", raising=False)
    monkeypatch.delenv("KNOWLEDGE_REVIEW_PROGRESS", raising=False)
    reset_auth_state()
    repository = reset_source_repository()
    repository.policy = _POLICY
    repository.embedding_model = "BAAI/bge-m3"
    repository.embedding_revision = "rev-1"
    repository.expected_dim = 8
    return TestClient(app)


def _auth(client: TestClient) -> str:
    response = client.post(
        "/api/v1/admin/session",
        json={"username": "admin", "password": "test-password-value"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["authenticated"] is True
    assert "admin_session" in response.headers["set-cookie"].lower() or "admin_session" in client.cookies
    assert "httponly" in response.headers["set-cookie"].lower()
    return body["csrf_token"]


def _headers(csrf: str) -> dict[str, str]:
    return {"X-CSRF-Token": csrf}


def test_unauthenticated_admin_routes_are_rejected(monkeypatch):
    client = _client(monkeypatch)
    assert client.get("/api/v1/admin/knowledge").status_code == 401
    assert client.post("/api/v1/admin/knowledge", json=_fields()).status_code == 401


def test_login_logout_and_csrf(monkeypatch):
    client = _client(monkeypatch)
    failed = client.post("/api/v1/admin/session", json={"username": "admin", "password": "wrong-password"})
    assert failed.status_code == 401
    csrf = _auth(client)
    assert client.get("/api/v1/admin/session").json()["authenticated"] is True
    missing = client.post("/api/v1/admin/knowledge", json=_fields())
    assert missing.status_code == 403
    created = client.post("/api/v1/admin/knowledge", json=_fields(), headers=_headers(csrf))
    assert created.status_code == 200
    logged_out = client.delete("/api/v1/admin/session", headers=_headers(csrf))
    assert logged_out.status_code == 200
    assert client.get("/api/v1/admin/knowledge").status_code == 401


def test_login_lockout(monkeypatch):
    client = _client(monkeypatch)
    for _ in range(5):
        response = client.post(
            "/api/v1/admin/session",
            json={"username": "admin", "password": "wrong-password"},
        )
        assert response.status_code == 401
    locked = client.post(
        "/api/v1/admin/session",
        json={"username": "admin", "password": "test-password-value"},
    )
    assert locked.status_code == 429


def test_expired_session_is_rejected(monkeypatch):
    client = _client(monkeypatch)
    issued = issue_session(ttl_seconds=-5)
    client.cookies.set("admin_session", issued.token)
    assert client.get("/api/v1/admin/session").json()["authenticated"] is False
    assert client.get("/api/v1/admin/knowledge").status_code == 401


def test_document_round_trip_and_draft_is_not_public(monkeypatch):
    client = _client(monkeypatch)
    csrf = _auth(client)
    created = client.post(
        "/api/v1/admin/knowledge",
        json=_fields(body="DRAFT-SENTINEL-BODY"),
        headers=_headers(csrf),
    )
    assert created.status_code == 200
    assert created.json()["id"] == "PRJ-001"
    again = client.get("/api/v1/admin/knowledge/PRJ-001")
    assert again.json()["body"] == "DRAFT-SENTINEL-BODY"
    updated = client.put(
        "/api/v1/admin/knowledge/PRJ-001",
        json=_fields(title="Revised title", body="DRAFT-SENTINEL-BODY"),
        headers=_headers(csrf),
    )
    assert updated.status_code == 200
    assert client.get("/api/v1/admin/knowledge/PRJ-001").json()["title"] == "Revised title"
    public = client.get("/api/v1/public/projects")
    assert public.status_code == 200
    assert public.json()["projects"] == []
    assert "DRAFT-SENTINEL-BODY" not in public.text
    assert "source_path" not in public.text


def test_held_document_can_be_stored_but_not_published(monkeypatch):
    client = _client(monkeypatch)
    csrf = _auth(client)
    held = client.post(
        "/api/v1/admin/knowledge",
        json=_fields(
            id="ACT-002",
            type="activities",
            title="Held activity",
            body="Held synthetic note.",
            review_status="review_pending",
            disposition="hold",
            approval=None,
            verified=False,
        ),
        headers=_headers(csrf),
    )
    assert held.status_code == 200
    assert held.json()["disposition"] == "hold"
    rejected = client.post("/api/v1/admin/knowledge/ACT-002/publish", headers=_headers(csrf))
    assert rejected.status_code == 422
    assert "ACT-002" not in client.get("/api/v1/public/graph").text


def test_private_and_sensitive_storage_are_separated(monkeypatch):
    client = _client(monkeypatch)
    csrf = _auth(client)
    private = client.post(
        "/api/v1/admin/knowledge",
        json=_fields(id="PRIVATE-001", type="projects", visibility="private"),
        headers=_headers(csrf),
    )
    assert private.status_code == 422
    assert private.json()["detail"] == "cloud_excluded"
    pending = client.post(
        "/api/v1/admin/knowledge",
        json=_fields(id="PRO-002", type="profile", title="Display profile", body="Display profile."),
        headers=_headers(csrf),
    )
    assert pending.status_code == 422
    assert pending.json()["detail"] == "sensitive_storage_approval_required"


def test_publish_history_relations_and_incremental_embedding(monkeypatch):
    client = _client(monkeypatch)
    csrf = _auth(client)
    repository = reset_source_repository()
    repository.policy = _POLICY
    repository.embedding_model = "BAAI/bge-m3"
    repository.embedding_revision = "rev-1"
    repository.expected_dim = 8
    # The reset above dropped the document store after login. Login does not need it.
    client.post("/api/v1/admin/knowledge", json=_fields(), headers=_headers(csrf))
    client.post(
        "/api/v1/admin/knowledge",
        json=_fields(id="PRJ-002", title="Second project", body="Second synthetic project."),
        headers=_headers(csrf),
    )
    added = client.post(
        "/api/v1/admin/knowledge/PRJ-001/relations",
        json={
            "target_id": "PRJ-002",
            "relation_type": "RELATED_TO",
            "direction": "outgoing",
            "basis": "BASIS-SENTINEL",
            "status": "source_reviewed",
        },
        headers=_headers(csrf),
    )
    assert added.status_code == 200
    first = client.post("/api/v1/admin/knowledge/PRJ-001/publish", headers=_headers(csrf))
    second = client.post("/api/v1/admin/knowledge/PRJ-002/publish", headers=_headers(csrf))
    assert first.status_code == 200
    assert second.status_code == 200
    assert repository.embed_calls == ["PRJ-001", "PRJ-002"]
    # Republish the second document so the relation's other end is already in the projection,
    # then publish the first again after the relation exists. Metadata-only edits do not embed.
    client.put(
        "/api/v1/admin/knowledge/PRJ-001",
        json=_fields(verification_scope="updated scope"),
        headers=_headers(csrf),
    )
    metadata = client.post("/api/v1/admin/knowledge/PRJ-001/publish", headers=_headers(csrf))
    assert metadata.status_code == 200
    assert metadata.json()["embedded"] is False
    assert repository.embed_calls == ["PRJ-001", "PRJ-002"]
    client.put(
        "/api/v1/admin/knowledge/PRJ-002",
        json=_fields(id="PRJ-002", title="Second project revised", body="Second synthetic project."),
        headers=_headers(csrf),
    )
    changed = client.post("/api/v1/admin/knowledge/PRJ-002/publish", headers=_headers(csrf))
    assert changed.status_code == 200
    assert changed.json()["embedded"] is True
    assert repository.embed_calls == ["PRJ-001", "PRJ-002", "PRJ-002"]
    history = client.get("/api/v1/admin/knowledge/PRJ-001/history").json()["history"]
    assert [item["action"] for item in history].count("draft") >= 1
    revisions = client.get("/api/v1/admin/knowledge/PRJ-001/revisions").json()["revisions"]
    assert len(revisions) >= 2
    public = client.get("/api/v1/public/graph").text
    assert "BASIS-SENTINEL" not in public
    assert "embedding" not in public
    removed = client.delete(
        "/api/v1/admin/knowledge/PRJ-001/relations/PRJ-001|RELATED_TO|PRJ-002",
        headers=_headers(csrf),
    )
    assert removed.status_code == 200
    assert client.get("/api/v1/admin/relations").json()["count"] == 0


def test_model_revision_mismatch_reembeds_without_loading_weights(monkeypatch):
    client = _client(monkeypatch)
    csrf = _auth(client)
    repository = reset_source_repository()
    repository.policy = _POLICY
    repository.embedding_model = "BAAI/bge-m3"
    repository.embedding_revision = "rev-1"
    repository.expected_dim = 8
    client.post("/api/v1/admin/knowledge", json=_fields(), headers=_headers(csrf))
    assert client.post("/api/v1/admin/knowledge/PRJ-001/publish", headers=_headers(csrf)).status_code == 200
    repository.embedding_revision = "rev-2"
    again = client.post("/api/v1/admin/knowledge/PRJ-001/publish", headers=_headers(csrf))
    assert again.status_code == 200
    assert again.json()["embedded"] is True
    assert again.json()["weights_loaded"] is False
    assert repository.embed_calls == ["PRJ-001", "PRJ-001"]


def test_failed_publish_keeps_the_previous_version(monkeypatch):
    client = _client(monkeypatch)
    csrf = _auth(client)
    repository = reset_source_repository()
    repository.policy = _POLICY
    repository.embedding_model = "BAAI/bge-m3"
    repository.embedding_revision = "rev-1"
    repository.expected_dim = 8
    client.post("/api/v1/admin/knowledge", json=_fields(title="Version one"), headers=_headers(csrf))
    assert client.post("/api/v1/admin/knowledge/PRJ-001/publish", headers=_headers(csrf)).status_code == 200
    client.put(
        "/api/v1/admin/knowledge/PRJ-001",
        json=_fields(title="Version two", third_party=None),
        headers=_headers(csrf),
    )
    rejected = client.post("/api/v1/admin/knowledge/PRJ-001/publish", headers=_headers(csrf))
    assert rejected.status_code == 422
    assert client.get("/api/v1/public/projects").json()["projects"][0]["title"] == "Version one"
    assert repository.embed_calls == ["PRJ-001"]
    client.put(
        "/api/v1/admin/knowledge/PRJ-001",
        json=_fields(title="Version three", body="Uses Python after a failed write."),
        headers=_headers(csrf),
    )
    repository.fail_before_commit = True
    failed = client.post("/api/v1/admin/knowledge/PRJ-001/publish", headers=_headers(csrf))
    assert failed.status_code == 422
    assert client.get("/api/v1/public/projects").json()["projects"][0]["title"] == "Version one"
    repository.fail_before_commit = False
    repository.fail_verification = True
    verified = client.post("/api/v1/admin/knowledge/PRJ-001/publish", headers=_headers(csrf))
    assert verified.status_code == 409
    assert client.get("/api/v1/public/projects").json()["projects"][0]["title"] == "Version one"


def test_unpublish_removes_projection_and_public_project(monkeypatch):
    client = _client(monkeypatch)
    csrf = _auth(client)
    repository = reset_source_repository()
    repository.policy = _POLICY
    repository.embedding_model = "BAAI/bge-m3"
    repository.embedding_revision = "rev-1"
    repository.expected_dim = 8
    client.post(
        "/api/v1/admin/knowledge",
        json=_fields(body="UniqueSyntheticToken Python"),
        headers=_headers(csrf),
    )
    assert client.post("/api/v1/admin/knowledge/PRJ-001/publish", headers=_headers(csrf)).status_code == 200
    assert repository.published_chunk_ids_containing("UniqueSyntheticToken") == ["PRJ-001"]
    saved = client.put(
        "/api/v1/admin/portfolio/prj-001",
        json={
            "slug": "prj-001",
            "title": "Synthetic project",
            "summary": "Synthetic summary",
            "document_ids": ["PRJ-001"],
            "skills": ["Python"],
            "display_order": 2,
            "featured": True,
            "image_url": "https://example.com/project.png",
            "outcomes": [{"text": "Synthetic outcome", "scope": "personal", "verified": True}],
            "links": [{"label": "Site", "href": "https://example.com"}],
        },
        headers=_headers(csrf),
    )
    assert saved.status_code == 200
    assert saved.json()["public_enabled"] is True
    order_only = client.put(
        "/api/v1/admin/portfolio/prj-001",
        json={
            "slug": "prj-001",
            "title": "Synthetic project",
            "summary": "Synthetic summary",
            "document_ids": ["PRJ-001"],
            "skills": ["Python"],
            "display_order": 9,
            "featured": False,
            "image_url": "https://example.com/other.png",
            "outcomes": [{"text": "Synthetic outcome", "scope": "personal", "verified": True}],
            "links": [{"label": "Site", "href": "https://example.com"}],
        },
        headers=_headers(csrf),
    )
    assert order_only.status_code == 200
    assert repository.embed_calls == ["PRJ-001"]
    inconsistent = client.put(
        "/api/v1/admin/portfolio/prj-001",
        json={
            "slug": "prj-001",
            "title": "Synthetic project",
            "document_ids": ["PRJ-001"],
            "skills": ["NotInSource"],
            "display_order": 9,
        },
        headers=_headers(csrf),
    )
    assert inconsistent.json()["public_enabled"] is False
    client.put(
        "/api/v1/admin/portfolio/prj-001",
        json={
            "slug": "prj-001",
            "title": "Synthetic project",
            "document_ids": ["PRJ-001"],
            "skills": ["Python"],
            "display_order": 1,
            "featured": True,
        },
        headers=_headers(csrf),
    )
    listed = client.get("/api/v1/public/projects").json()["projects"]
    assert listed[0]["title"] == "Synthetic project"
    assert listed[0]["skills"] == ["Python"]
    removed = client.post("/api/v1/admin/knowledge/PRJ-001/unpublish", headers=_headers(csrf))
    assert removed.status_code == 200
    assert repository.published_chunk_ids_containing("UniqueSyntheticToken") == []
    assert client.get("/api/v1/public/projects").json()["projects"] == []
    assert client.get("/api/v1/admin/knowledge/PRJ-001").json()["body"] == "UniqueSyntheticToken Python"


def test_published_mode_does_not_read_the_vault_or_write_live_neo4j(monkeypatch):
    client = _client(monkeypatch)
    csrf = _auth(client)
    repository = reset_source_repository()
    repository.policy = _POLICY
    repository.embedding_model = "BAAI/bge-m3"
    repository.embedding_revision = "rev-1"
    repository.expected_dim = 8
    client.post("/api/v1/admin/knowledge", json=_fields(), headers=_headers(csrf))
    client.post("/api/v1/admin/knowledge/PRJ-001/publish", headers=_headers(csrf))
    assert client.get("/api/v1/public/projects").json()["projects"][0]["slug"] == "prj-001"
    monkeypatch.setenv("KNOWLEDGE_SOURCE_BACKEND", "neo4j")
    assert client.get("/api/v1/public/projects").status_code == 503
    blocked = client.post("/api/v1/admin/knowledge", json=_fields(id="PRJ-009"), headers=_headers(csrf))
    assert blocked.status_code == 503
    assert blocked.json()["detail"] == "neo4j_unavailable"


def test_neo4j_adapter_refuses_live_writes_and_avoids_note_labels():
    document = build_knowledge_document(
        document_id="PRJ-001",
        document_type="projects",
        title="Synthetic",
        body="Synthetic body",
    )
    relation = build_relation(
        source_id="PRJ-001",
        relation_type="RELATED_TO",
        target_id="PRJ-002",
        status="source_reviewed",
        basis="hidden",
    )
    disabled = Neo4jSourceRepository(permit_live=False)

    class Recorder:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def run(self, statement: str, params: dict) -> None:
            self.calls.append(statement)

    try:
        disabled.upsert_document(Recorder(), document)
    except MigrationApplyDisabled as exc:
        assert str(exc) == "live_source_write_disabled"
    else:
        raise AssertionError("live write was not refused")
    recorder = Recorder()
    Neo4jSourceRepository(permit_live=True).upsert_document(recorder, document)
    Neo4jSourceRepository(permit_live=True).upsert_relation(recorder, relation)
    assert "KnowledgeDocument" in recorder.calls[0]
    assert ":Note" not in recorder.calls[0]
    assert "DOCUMENT_RELATION" in recorder.calls[1]
    assert "basis" not in recorder.calls[1] or "$basis" in recorder.calls[1]


def test_source_transfer_plan_preserves_review_meaning_without_writes():
    progress = {
        "ACT-002": ReviewProgressEntry(document_id="ACT-002", disposition="hold", accepted_decisions=[]),
        "PRJ-003": ReviewProgressEntry(document_id="PRJ-003", disposition="exclude", accepted_decisions=[]),
    }
    original = {key: value.model_dump() for key, value in progress.items()}
    documents = [
        build_knowledge_document(
            document_id="PRJ-001",
            document_type="projects",
            title="Eligible",
            body="Eligible synthetic body",
            visibility="public",
            review_status="source_reviewed",
            retrieval_policy="rag",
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
        build_knowledge_document(
            document_id="PRO-002",
            document_type="profile",
            title="Display",
            body="Display synthetic body",
            visibility="public",
            retrieval_policy="display_only",
        ),
        build_knowledge_document(
            document_id="PRJ-003",
            document_type="projects",
            title="Excluded review",
            body="Excluded synthetic body",
            visibility="public",
            review_status="source_reviewed",
            retrieval_policy="rag",
        ),
    ]
    relations = [
        build_relation(
            source_id="PRJ-001",
            relation_type="RELATED_TO",
            target_id="ACT-002",
            status="source_reviewed",
            basis="do-not-copy",
        ),
        build_relation(
            source_id="PRIVATE-001",
            relation_type="RELATED_TO",
            target_id="PRJ-001",
            status="source_reviewed",
            basis="do-not-copy",
        ),
    ]
    plan = build_source_transfer_plan(documents, relations, progress)
    summary = plan.summary()
    assert plan.writes_executed == 0
    assert summary["publication_applied"] == 0
    assert "PRJ-001" in summary["stored_ids"]
    assert "ACT-002" in summary["held_ids"]
    assert "PRIVATE-001" in summary["excluded_ids"]
    assert "PRO-002" in summary["pending_sensitive_ids"]
    assert "PRJ-003" in summary["excluded_ids"]
    assert summary["relations_included"] == 1
    assert summary["relations_excluded"] == 1
    assert "do-not-copy" not in str(summary)
    assert {key: value.model_dump() for key, value in progress.items()} == original


def test_approved_transfer_gate_refuses_a_smaller_or_sensitive_corpus():
    document = build_knowledge_document(
        document_id="PRJ-001",
        document_type="projects",
        title="Eligible",
        body="Eligible synthetic body",
        source=["person@example.com"],
        visibility="public",
        review_status="source_reviewed",
        retrieval_policy="rag",
    )
    blockers = approved_transfer_blockers(
        approved={"source_fingerprint": "different", "documents": [], "storage_summary": {}, "relations_included": []},
        documents=[document],
        relations=[],
        progress={},
        inventory={"note_count": 0, "chunk_count": 0, "semantic_relation_count": 0},
    )
    assert "source_fingerprint_mismatch" in blockers
    assert "stored_count_mismatch" in blockers
    assert "note_count_mismatch" in blockers
    assert any(item.startswith("sensitive_store_blocked:PRJ-001:email") for item in blockers)


def test_duplicate_publish_is_rejected_while_one_is_in_progress():
    repository = reset_source_repository()
    repository.policy = _POLICY
    repository.embedding_model = "BAAI/bge-m3"
    repository.embedding_revision = "rev-1"
    repository.expected_dim = 8
    repository.create_document(_fields())
    seen: list[str] = []

    def embedder(text: str) -> list[float]:
        seen.append(text)
        try:
            repository.publish("PRJ-001", embedder=lambda value: [0.0] * 8)
        except PublishConflict as exc:
            seen.append(exc.code)
        return [0.0] * 8

    result = repository.publish("PRJ-001", embedder=embedder)
    assert result["embedded"] is True
    assert seen[-1] == "publish_in_progress"


def test_local_admin_can_be_disabled(monkeypatch):
    monkeypatch.setenv("LOCAL_ADMIN_ENABLED", "0")
    client = TestClient(app)
    response = client.get("/local-admin/review/documents")
    assert response.status_code == 404
    assert response.json()["detail"] == "local_admin_disabled"


def test_duplicate_document_id_is_rejected(monkeypatch):
    client = _client(monkeypatch)
    csrf = _auth(client)
    assert client.post("/api/v1/admin/knowledge", json=_fields(), headers=_headers(csrf)).status_code == 200
    duplicate = client.post("/api/v1/admin/knowledge", json=_fields(), headers=_headers(csrf))
    assert duplicate.status_code == 409
    allocated = client.post(
        "/api/v1/admin/knowledge",
        json=_fields(id=None, title="Allocated"),
        headers=_headers(csrf),
    )
    assert allocated.status_code == 200
    assert allocated.json()["id"] == "PRJ-002"


def test_admin_trace_token_is_not_the_session_secret(monkeypatch):
    monkeypatch.setenv("ADMIN_TRACE_TOKEN", "trace-token-value")
    monkeypatch.delenv("ADMIN_PASSWORD_HASH", raising=False)
    monkeypatch.delenv("ADMIN_SESSION_SECRET", raising=False)
    reset_auth_state()
    client = TestClient(app)
    response = client.post(
        "/api/v1/admin/session",
        json={"username": "admin", "password": "trace-token-value"},
    )
    assert response.status_code == 503


def test_review_and_batch_publish_routes(monkeypatch):
    client = _client(monkeypatch)
    assert client.get("/api/v1/admin/knowledge/review").status_code == 401
    assert client.post("/api/v1/admin/knowledge/publish-batch", json={"document_ids": ["X"]}).status_code == 401
    headers = _headers(_auth(client))
    created = client.post(
        "/api/v1/admin/knowledge",
        json=_fields(publication_categories=[], third_party=None, disposition=None),
        headers=headers,
    ).json()
    document_id = created["id"]
    batch = {"document_ids": [document_id]}
    refused = client.post("/api/v1/admin/knowledge/publish-batch", json=batch, headers=headers).json()
    assert refused["results"][0]["errors"] == ["disposition_not_approved"]

    row = client.get("/api/v1/admin/knowledge/review").json()["documents"][0]
    review = {
        "publication_categories": ["not-a-category"],
        "third_party_confirmed": True,
        "disposition": "approve",
        "storage_version": row["storage_version"],
    }
    url = f"/api/v1/admin/knowledge/{document_id}/review"
    assert client.put(url, json=review, headers=headers).status_code == 422
    review["publication_categories"] = ["프로젝트 상세 내용"]
    assert client.put(url, json=review).status_code == 403
    assert client.put(url, json=review, headers=headers).status_code == 200
    done = client.post("/api/v1/admin/knowledge/publish-batch", json=batch, headers=headers).json()
    assert done["results"][0]["status"] == "published"
    assert client.get("/api/v1/public/graph").json()["nodes"]


def test_profile_recovery_needs_review_and_rejects_restricted_text(monkeypatch, tmp_path):
    client = _client(monkeypatch)
    path = tmp_path / "candidate.json"
    monkeypatch.setenv("KNOWLEDGE_PROFILE_CANDIDATE", str(path))
    headers = _headers(_auth(client))
    url = "/api/v1/admin/profile-recovery"
    assert client.get(url).json() == {"candidate": None, "saved": False}
    candidate = {
        "title": "Synthetic", "body": "Reviewed.", "source": ["fixture"], "verification_scope": "fixture",
        "legacy_approval": "approved_2026-01-01", "relations": [], "findings": {}, "relations_skipped": [],
    }
    path.write_text(json.dumps(candidate), encoding="utf-8")
    payload = {"title": "Synthetic", "body": "Reviewed.", "confirm_reviewed": True}
    assert client.post(url, json={**payload, "confirm_reviewed": False}, headers=headers).status_code == 422
    leaked = client.post(url, json={**payload, "body": "생년월일 2000-01-01"}, headers=headers)
    assert leaked.status_code == 422
    assert "2000-01-01" not in leaked.text
    saved = client.post(url, json=payload, headers=headers)
    assert saved.status_code == 200, saved.text
    assert saved.json()["published"] is False
    assert client.get(url).json()["saved"] is True
