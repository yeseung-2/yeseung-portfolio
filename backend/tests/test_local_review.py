"""Local review API, manifest gates, and permissions."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from app.knowledge.embedding_revision import execution_reuse, initial_embedding_plan
from app.knowledge.errors import MigrationApplyDisabled
from app.knowledge.filesec import restrict_private_tree
from app.knowledge.legacy import VectorReuseAssessment
from app.knowledge.live_apply import apply_confirmed
from app.knowledge.neo4j_repository import missing_live_gates
from app.main import app


def _policy(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "approved_date": "2026-01-01",
                "approved_categories": ["프로젝트 상세 내용", "실명 및 영문명"],
                "third_party": "anonymized_only",
                "default": "private",
                "unverified": "exclude_from_rag",
                "allowed_relation_status": "source_reviewed",
            }
        ),
        encoding="utf-8",
    )


def _note(root: Path, folder: str, name: str, meta: dict, body: str) -> None:
    path = root / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    dumped = yaml.safe_dump(meta, allow_unicode=True, sort_keys=True)
    path.write_text(f"---\n{dumped}---\n{body}", encoding="utf-8")


def _vault(root: Path) -> None:
    common = {
        "visibility": "public",
        "verified": True,
        "source": "fixture",
        "status": "source_reviewed",
        "approval": "approved_2026-01-01",
        "verification_scope": "fixture",
        "retrieval_policy": "rag",
        "relations": [],
    }
    _note(
        root,
        "01_Projects",
        "one.md",
        {"id": "SYN-001", "type": "projects", "title": "Synthetic one", **common},
        "Synthetic body.",
    )
    _note(
        root,
        "01_Projects",
        "two.md",
        {"id": "SYN-002", "type": "projects", "title": "Synthetic two", **common},
        "Second body.",
    )
    _note(
        root,
        "00_Profile",
        "dob.md",
        {"id": "SYN-DOB", "type": "profile", "title": "Synthetic profile", **common},
        "경력 요약\n생년월일: 1900-01-01\n이후 문장",
    )
    private = dict(common)
    private.update(
        {
            "id": "SYN-PRIVATE",
            "type": "private",
            "title": "Synthetic private",
            "visibility": "private",
            "verified": False,
            "status": "review_pending",
            "approval": "not_approved",
            "retrieval_policy": "excluded",
        }
    )
    _note(root, "99_Private", "private.md", private, "Private sentence.")
    pending = dict(common)
    pending.update(
        {
            "id": "SYN-HOLD",
            "type": "projects",
            "title": "Synthetic hold",
            "verified": False,
            "status": "review_pending",
            "approval": None,
        }
    )
    _note(root, "01_Projects", "hold.md", pending, "Pending body.")


def _client(tmp_path: Path) -> TestClient:
    vault = tmp_path / "vault"
    policy = tmp_path / "policy.json"
    _vault(vault)
    _policy(policy)
    os.environ["KNOWLEDGE_VAULT_PATH"] = str(vault)
    os.environ["KNOWLEDGE_POLICY_PATH"] = str(policy)
    os.environ["KNOWLEDGE_REVIEW_PROGRESS"] = str(tmp_path / "review-progress.json")
    os.environ["KNOWLEDGE_APPROVED_MANIFEST"] = str(tmp_path / "approved-manifest.json")
    return TestClient(app, client=("127.0.0.1", 50000))


def test_remote_and_forwarded_clients_are_rejected(tmp_path: Path):
    _client(tmp_path)
    remote = TestClient(app, client=("10.1.1.1", 9))
    assert remote.get("/local-admin/review/documents").status_code == 403
    local = TestClient(app, client=("127.0.0.1", 50000))
    forwarded = local.get(
        "/local-admin/review/documents",
        headers={"X-Forwarded-For": "10.1.1.1"},
    )
    assert forwarded.status_code == 403


def test_review_decisions_persist_and_manifest_excludes_secrets(tmp_path: Path):
    client = _client(tmp_path)
    listing = client.get("/local-admin/review/documents", params={"review_filter": "pii"})
    assert listing.status_code == 200
    ids = [item["document_id"] for item in listing.json()["documents"]]
    assert ids == ["SYN-DOB"]
    detail = client.get("/local-admin/review/documents/SYN-DOB")
    assert detail.status_code == 200
    body = detail.json()
    assert "생년월일" not in (body["review_body"] or "")
    assert "이후 문장" in body["review_body"]
    assert body["regex_is_not_complete"] is True
    private = client.get("/local-admin/review/documents/SYN-PRIVATE")
    assert private.json()["review_body"] is None
    assert private.json()["body_withheld"] == "cloud_excluded"
    assert "Private sentence." not in private.text
    blocked = client.put(
        "/local-admin/review/documents/SYN-PRIVATE",
        json={"disposition": "approve", "accepted_decisions": ["keep_private_exclude_cloud"]},
    )
    assert blocked.status_code == 409
    hold = client.put(
        "/local-admin/review/documents/SYN-HOLD",
        json={"disposition": "hold", "accepted_decisions": ["complete_source_review"]},
    )
    assert hold.status_code == 200
    assert hold.json()["accepted_decisions"] == []
    incomplete = client.put(
        "/local-admin/review/documents/SYN-001",
        json={"disposition": "approve", "accepted_decisions": []},
    )
    assert incomplete.status_code == 422
    bulk = client.put(
        "/local-admin/review/documents/SYN-001",
        json={"disposition": "approve", "accepted_decisions": [], "approve_all": True},
    )
    assert bulk.status_code == 422
    first = client.get("/local-admin/review/documents/SYN-001").json()
    approved = client.put(
        "/local-admin/review/documents/SYN-001",
        json={"disposition": "approve", "accepted_decisions": first["required_decisions"]},
    )
    assert approved.status_code == 200
    again = client.get("/local-admin/review/documents/SYN-001")
    assert again.json()["disposition"] == "approve"
    progress = Path(os.environ["KNOWLEDGE_REVIEW_PROGRESS"])
    assert progress.stat().st_mode & 0o777 == 0o600
    assert "Synthetic body." not in progress.read_text(encoding="utf-8")
    for document_id in ("SYN-002", "SYN-DOB", "SYN-PRIVATE"):
        row = client.get(f"/local-admin/review/documents/{document_id}").json()
        decision = "exclude" if document_id != "SYN-002" else "approve"
        accepted = row["required_decisions"] if decision == "approve" else []
        response = client.put(
            f"/local-admin/review/documents/{document_id}",
            json={"disposition": decision, "accepted_decisions": accepted},
        )
        assert response.status_code == 200
    created = client.post("/local-admin/review/manifest")
    assert created.status_code == 200
    assert created.json()["projection_loaded"] is False
    manifest = json.loads(Path(os.environ["KNOWLEDGE_APPROVED_MANIFEST"]).read_text(encoding="utf-8"))
    encoded = json.dumps(manifest, ensure_ascii=False)
    assert "생년월일" not in encoded
    assert "Private sentence." not in encoded
    assert manifest["selections"]
    assert "SYN-PRIVATE" in manifest["excluded_ids"]
    assert "SYN-HOLD" in manifest["held_ids"]


def test_embedding_plan_reembeds_when_revision_is_only_the_model_id():
    plan = initial_embedding_plan(stored_revisions=["BAAI/bge-m3"])
    assert plan["identity_confirmed"] is False
    assert plan["action"] == "reembed_approved_with_local_revision"
    revised = execution_reuse(
        [
            VectorReuseAssessment(
                document_id="SYN-001",
                disposition="possible_reuse",
                reasons=["embedding_input_matches"],
            )
        ],
        identity_confirmed=False,
    )
    assert revised[0].disposition == "reembed"
    assert "revision_identity_unconfirmed" in revised[0].reasons


def test_live_gates_and_unloaded_projection_do_not_open_a_database(tmp_path: Path):
    missing = missing_live_gates(
        permit_live=False,
        approved_manifest=None,
        backup_path=None,
        snapshot_path=None,
        plan_confirmed=False,
        pii_cleared=False,
    )
    assert "live_migration_not_permitted" in missing
    assert "approved_manifest_required" in missing
    manifest = tmp_path / "approved-manifest.json"
    backup = tmp_path / "backup.json"
    snapshot = tmp_path / "snapshot.json"
    manifest.write_text(json.dumps({"projection_loaded": False}), encoding="utf-8")
    backup.write_text("{}", encoding="utf-8")
    snapshot.write_text("{}", encoding="utf-8")

    class Manager:
        def connect(self) -> None:
            raise AssertionError("database was contacted")

    with pytest.raises(MigrationApplyDisabled, match="projection_not_loaded"):
        apply_confirmed(
            vault=tmp_path,
            policy_path=tmp_path / "policy.json",
            approved_manifest=manifest,
            backup_path=backup,
            snapshot_path=snapshot,
            plan_confirmed=True,
            pii_cleared=True,
            permit_live=True,
            manager=Manager(),
        )


def test_migration_cache_permissions_do_not_rewrite_snapshot_bytes(tmp_path: Path):
    cache = tmp_path / "knowledge-migration"
    cache.mkdir()
    snapshot = cache / "evaluation-snapshot.json"
    snapshot.write_text('{"notes":[]}', encoding="utf-8")
    before = snapshot.read_bytes()
    os.chmod(cache, 0o755)
    os.chmod(snapshot, 0o644)
    restrict_private_tree(cache)
    assert snapshot.read_bytes() == before
    assert cache.stat().st_mode & 0o777 == 0o700
    assert snapshot.stat().st_mode & 0o777 == 0o600
