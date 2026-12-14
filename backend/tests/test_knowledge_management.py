"""Offline tests for the knowledge model, importer, publication gate, and dry run."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from app.ingestion.chunking import _compose_note_text
from app.ingestion.pii import scan_restricted_knowledge_text, scan_text_for_pii
from app.ingestion.publication_policy import PublicationPolicyError
from app.ingestion.schemas import NoteRecord
from app.ingestion.validate import validate_document
from app.knowledge.backup import (
    assert_backup_restorable,
    export_backup,
    manifest_from_payload,
    restore_backup,
    verify_restore_payload,
)
from app.knowledge.cypher_guard import ReadOnlyQueryError, assert_readonly, run_read
from app.knowledge.errors import MigrationApplyDisabled
from app.knowledge.hashing import content_hash, embedding_input_hash, embedding_input_text
from app.knowledge.importer import baseline_rag_payload, import_vault, render_markdown
from app.knowledge.inventory import collect_inventory
from app.knowledge.migration import apply_migration, plan_migration
from app.knowledge.models import (
    DocumentRevision,
    ProjectionNote,
    ProjectionRelation,
    ProjectionSnapshot,
    build_draft,
    build_knowledge_document,
    next_revision,
)
from app.knowledge.publication import (
    apply_publication,
    evaluate_publication,
    load_strict_publication_policy,
)
from app.knowledge.repository import KnowledgeRepository
from app.knowledge.schema import apply_management_schema, management_schema_statements
from app.retrieval import neo4j_store

FIXTURES = Path(__file__).parent / "fixtures"
POLICY = FIXTURES / "ingestion_policy.json"
PUB_LEGACY = FIXTURES / "publication_policy_legacy.json"


def _policy(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "approved_date": "2026-01-01",
                "approved_categories": ["프로젝트 상세 내용", "휴대전화 번호"],
                "third_party": "anonymized_only",
                "default": "private",
                "unverified": "exclude_from_rag",
                "allowed_relation_status": "source_reviewed",
                "blocked_note_ids": ["SYN-BLOCK"],
            }
        ),
        encoding="utf-8",
    )


def _frontmatter(meta: dict, body: str) -> str:
    dumped = yaml.safe_dump(meta, allow_unicode=True, sort_keys=True)
    return f"---\n{dumped}---\n{body}"


def _write(root: Path, relative: str, meta: dict, body: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_frontmatter(meta, body), encoding="utf-8")


def _meta(document_id: str, **overrides) -> dict:
    meta = {
        "id": document_id,
        "type": "projects",
        "title": f"Synthetic {document_id}",
        "visibility": "public",
        "verified": True,
        "source": "fixture",
        "status": "source_reviewed",
        "approval": "approved_2026-01-01",
        "verification_scope": "fixture",
        "retrieval_policy": "rag",
        "related": [],
        "links": [],
        "publication_categories": ["프로젝트 상세 내용"],
        "third_party": "anonymized",
    }
    meta.update(overrides)
    return meta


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
        publication_categories=["프로젝트 상세 내용"],
        third_party="anonymized",
    )
    fields.update(overrides)
    return build_knowledge_document(**fields)


def _projection(document, **overrides) -> ProjectionNote:
    payload = dict(
        note_id=document.id,
        note_type=document.type,
        content_hash=document.content_hash,
        metadata_hash=document.metadata_hash,
        embedding_input_hash=document.embedding_input_hash,
        chunk_embedding_input_hash=document.embedding_input_hash,
        chunk_count=1,
        embedding_model="BAAI/bge-m3",
        embedding_revision="rev-1",
        embedding_dim=1024,
        legacy=True,
    )
    payload.update(overrides)
    return ProjectionNote(**payload)


def test_vault_parsing_preserves_body_and_extra_metadata(tmp_path: Path):
    body = "\nKeep this Markdown line.\r\n"
    _write(
        tmp_path,
        "notes/a.md",
        {**_meta("SYN-001"), "custom_flag": "keep", "links": ["[[SYN-002]]"], "related": ["SYN-002"]},
        body,
    )
    result = import_vault(tmp_path)
    document = result.documents[0]
    assert document.body == body
    assert document.extra_metadata == {"custom_flag": "keep"}
    assert document.links == ["[[SYN-002]]"]
    assert result.relations == []
    rendered = render_markdown(document)
    round_trip_root = tmp_path / "round"
    (round_trip_root / "notes").mkdir(parents=True)
    (round_trip_root / "notes" / "a.md").write_text(rendered, encoding="utf-8")
    again = import_vault(round_trip_root).documents[0]
    assert again.body == body
    assert again.extra_metadata["custom_flag"] == "keep"
    assert again.approval == "approved_2026-01-01"


def test_string_and_list_source_fields(tmp_path: Path):
    _write(tmp_path, "a.md", _meta("SYN-001", title="Same title", source="alpha"), "Body")
    _write(tmp_path, "b.md", _meta("SYN-002", title="Same title", source=["beta", "gamma"]), "Body")
    result = import_vault(tmp_path)
    by_id = {item.id: item for item in result.documents}
    assert by_id["SYN-001"].source == ["alpha"]
    assert by_id["SYN-001"].source_form == "string"
    assert by_id["SYN-002"].source == ["beta", "gamma"]
    assert by_id["SYN-002"].source_form == "list"
    assert by_id["SYN-001"].content_hash == by_id["SYN-002"].content_hash
    assert by_id["SYN-001"].metadata_hash != by_id["SYN-002"].metadata_hash
    rendered = render_markdown(by_id["SYN-001"])
    assert "source: alpha" in rendered


def test_template_documentation_and_assets_are_excluded(tmp_path: Path):
    _write(tmp_path, "90_Templates/template.md", {"id": None, "title": "Template"}, "ignore")
    (tmp_path / "START HERE.md").write_text("documentation", encoding="utf-8")
    (tmp_path / "80_Assets").mkdir()
    (tmp_path / "80_Assets" / "image.bin").write_bytes(b"\x00\x01")
    _write(tmp_path, "notes/a.md", _meta("SYN-001"), "Body")
    result = import_vault(tmp_path)
    assert [item.id for item in result.documents] == ["SYN-001"]
    codes = {item.code for item in result.findings}
    assert "template_excluded" in codes
    assert "documentation_excluded" in codes
    assert "asset_excluded" in codes


def test_duplicate_ids_are_unresolved(tmp_path: Path):
    _write(tmp_path, "b.md", _meta("SYN-001"), "one")
    _write(tmp_path, "a.md", _meta("SYN-001"), "two")
    result = import_vault(tmp_path)
    assert result.documents == []
    assert result.unresolved_duplicate_ids == ["SYN-001"]
    assert any(item.code == "duplicate_id" for item in result.findings)


def test_relation_direction_missing_target_and_unsupported_type(tmp_path: Path):
    _write(
        tmp_path,
        "a.md",
        {
            **_meta("SYN-001"),
            "relations": [
                {
                    "type": "RELATED_TO",
                    "target_id": "SYN-002",
                    "status": "source_reviewed",
                    "basis": "explicit",
                },
                {
                    "type": "NOT_A_REAL_REL",
                    "target_id": "SYN-MISSING",
                    "status": "source_reviewed",
                    "basis": "explicit",
                },
            ],
        },
        "Body",
    )
    _write(tmp_path, "b.md", _meta("SYN-002"), "Body")
    result = import_vault(tmp_path)
    keys = [item.relation_key for item in result.relations]
    assert "SYN-001|RELATED_TO|SYN-002" in keys
    assert "SYN-002|RELATED_TO|SYN-001" not in keys
    assert any(item.code == "missing_relation_target" for item in result.findings)
    unsupported = [item.detail for item in result.findings if item.code == "unsupported_relation_type"]
    assert unsupported == ["NOT_A_REAL_REL"]
    assert result.import_order == ["SYN-001", "SYN-002"]


def test_import_order_is_deterministic(tmp_path: Path):
    _write(tmp_path, "z.md", _meta("SYN-002"), "Body")
    _write(tmp_path, "a.md", _meta("SYN-001"), "Body")
    assert import_vault(tmp_path).import_order == ["SYN-001", "SYN-002"]


def test_content_and_embedding_hashes_are_deterministic():
    left = content_hash("Title", "a\r\nb  ")
    right = content_hash("Title", "a\nb")
    assert left == right
    assert embedding_input_hash("Title", "a\r\nb") == embedding_input_hash("Title", "a\nb")
    assert content_hash("Title", "one") != content_hash("Title", "two")
    assert content_hash("Title", "one") != embedding_input_hash("Title", "one")
    changed = _document(approval="approved_2026-01-02")
    original = _document()
    assert changed.content_hash == original.content_hash
    assert changed.embedding_input_hash == original.embedding_input_hash
    assert changed.metadata_hash != original.metadata_hash
    note = NoteRecord(
        id="SYN-001",
        type="projects",
        title="Synthetic title",
        source=["fixture"],
        visibility="public",
        verified=True,
        verification_scope="fixture",
        text="Synthetic body.",
        source_path="fixture.md",
    )
    assert embedding_input_text(note.title, note.text) == _compose_note_text(note)


def test_project_stage_id_is_not_a_revision():
    document = _document(document_id="PRJ-001-V2")
    revision = next_revision(document, [])
    assert revision.revision == 1
    assert revision.document_id == "PRJ-001-V2"
    later = next_revision(document, [revision])
    assert later.revision == 2
    draft = build_draft(document)
    assert draft.base_revision is None
    assert draft.document_id == "PRJ-001-V2"


def test_publication_policy_violations_and_missing_policy(tmp_path: Path):
    policy_path = tmp_path / "policy.json"
    _policy(policy_path)
    policy = load_strict_publication_policy(policy_path)
    missing_categories = _document(publication_categories=[])
    blocked = _document(document_id="SYN-BLOCK")
    unverified = _document(document_id="SYN-003", verified=False)
    batch = evaluate_publication([missing_categories, blocked, unverified], [], policy)
    by_id = {item.document_id: item for item in batch.decisions}
    assert "publication_categories_missing" in by_id["SYN-001"].errors
    assert "excluded_document_id" in by_id["SYN-BLOCK"].errors
    assert "not_verified" in by_id["SYN-003"].errors
    assert by_id["SYN-001"].rag_accepted is False
    assert by_id["SYN-001"].mutates_published_version is False
    with pytest.raises(PublicationPolicyError):
        load_strict_publication_policy(tmp_path / "missing.json")
    empty = evaluate_publication([_document()], [], None)
    assert empty.policy_error == "publication_policy_missing"
    assert empty.decisions == []
    with pytest.raises(PublicationPolicyError, match="approved_categories_not_configured"):
        load_strict_publication_policy(PUB_LEGACY)


def test_display_only_content_is_excluded_from_rag_export(tmp_path: Path):
    _write(
        tmp_path,
        "contact.md",
        _meta(
            "SYN-CONTACT",
            type="contact",
            retrieval_policy="display_only",
            publication_categories=["휴대전화 번호"],
        ),
        "Desk line 010-1234-5678.",
    )
    _write(
        tmp_path,
        "rrn.md",
        _meta("SYN-RRN", publication_categories=["프로젝트 상세 내용"]),
        "Code 000000-0000000 stays private.",
    )
    _write(tmp_path, "ok.md", _meta("SYN-OK"), "Synthetic body.")
    result = import_vault(tmp_path)
    payload = baseline_rag_payload(result)
    exported = {item["id"] for item in payload["notes"]}
    assert "SYN-CONTACT" not in exported
    assert "SYN-OK" in exported
    policy = load_strict_publication_policy(_write_policy(tmp_path))
    batch = evaluate_publication(result.documents, result.relations, policy)
    by_id = {item.document_id: item for item in batch.decisions}
    assert by_id["SYN-CONTACT"].rag_accepted is False
    assert by_id["SYN-CONTACT"].display_accepted is True
    assert by_id["SYN-RRN"].rag_accepted is False
    assert by_id["SYN-RRN"].display_accepted is False
    assert any("resident_registration_number" in item for item in by_id["SYN-RRN"].errors)
    assert "resident_registration_number" not in " ".join(
        scan_text_for_pii("Code 000000-0000000", context="note:x")
    )
    assert any(
        item.endswith("resident_registration_number")
        for item in scan_restricted_knowledge_text("Code 000000-0000000", context="note:x")
    )
    previous = [
        DocumentRevision(
            document_id="SYN-RRN",
            revision=3,
            content_hash="a" * 64,
            embedding_input_hash="b" * 64,
        )
    ]
    kept = apply_publication(by_id["SYN-RRN"], previous)
    assert [item.revision for item in kept] == [3]
    assert kept[0].content_hash == previous[0].content_hash


def _write_policy(tmp_path: Path) -> Path:
    path = tmp_path / "publication.json"
    _policy(path)
    return path


def test_baseline_ingestion_still_warns_instead_of_failing_closed():
    raw = {
        "schema_version": "0.3.0-test",
        "notes": [
            {
                "id": "note-career",
                "type": "career",
                "title": "Synthetic career",
                "source": "fixture",
                "visibility": "private",
                "verified": True,
                "verification_scope": "fixture",
                "text": "Synthetic body.",
                "source_path": "fixture/career.md",
            }
        ],
        "relations": [],
    }
    _, report = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_LEGACY),
    )
    assert report.ok is True
    assert report.eligible_note_ids == []
    assert any("visibility_not_public" in item for item in report.warnings)
    assert report.errors == []


def test_metadata_only_and_relation_changes():
    original = _document()
    other = _document(document_id="SYN-002")
    snapshot = ProjectionSnapshot(
        notes=[
            _projection(original, metadata_hash="0" * 64),
            _projection(other),
        ],
        relations=[
            ProjectionRelation(
                source_id="SYN-001",
                relation_type="RELATED_TO",
                target_id="SYN-002",
                status="source_reviewed",
                basis_hash="old",
            ),
            ProjectionRelation(
                source_id="SYN-002",
                relation_type="RELATED_TO",
                target_id="SYN-009",
                status="source_reviewed",
                basis_hash="gone",
            ),
        ],
        chunking_strategy="structure",
    )
    from app.knowledge.models import build_relation
    from app.knowledge.publication import RelationDecision

    kept = build_relation(
        source_id="SYN-001",
        relation_type="RELATED_TO",
        target_id="SYN-002",
        status="review_pending",
        basis="explicit",
    )
    added = build_relation(
        source_id="SYN-002",
        relation_type="ELABORATES",
        target_id="SYN-001",
        status="source_reviewed",
        basis="explicit",
    )
    policy = {
        "approved_categories": ["프로젝트 상세 내용"],
        "approved_date": "2026-01-01",
        "third_party_handling": "anonymized_only",
        "blocked_note_ids": frozenset(),
        "rag_exclude_note_ids": frozenset(),
    }
    batch = evaluate_publication([original, other], [kept, added], policy)
    plan = plan_migration(
        [original, other],
        [kept, added],
        snapshot,
        batch.decisions,
        [
            RelationDecision(relation_key=kept.relation_key, accepted=True),
            RelationDecision(relation_key=added.relation_key, accepted=True),
        ],
        expected_embedding_revision="rev-1",
    )
    by_id = {item.document_id: item for item in plan.documents}
    assert by_id["SYN-001"].classification == "metadata_only"
    assert by_id["SYN-001"].vector_reuse == "eligible"
    assert by_id["SYN-001"].legacy is True
    changes = {item.relation_key: item.change for item in plan.relations}
    assert changes[kept.relation_key] == "changed"
    assert changes[added.relation_key] == "added"
    assert changes["SYN-002|RELATED_TO|SYN-009"] == "removed"
    unproven = plan_migration(
        [original],
        [],
        ProjectionSnapshot(notes=[_projection(original)]),
        batch.decisions,
        expected_embedding_revision=None,
    )
    row = next(item for item in unproven.documents if item.document_id == "SYN-001")
    assert row.classification == "matching"
    assert row.vector_reuse == "reembed_required"
    assert row.vector_reuse_reason == "current_revision_not_compared"
    assert plan.writes_executed == 0


def test_existing_retrieval_queries_ignore_management_labels():
    source = Path(neo4j_store.__file__).read_text(encoding="utf-8")
    for label in (
        "KnowledgeDocument",
        "DocumentDraft",
        "DocumentRevision",
        "PortfolioProject",
        "PortfolioSettings",
        "DisplayContent",
        "DOCUMENT_RELATION",
    ):
        assert label not in source
    assert ":Note" in source and ":Chunk" in source
    statements = "\n".join(management_schema_statements())
    repository = KnowledgeRepository()
    cypher = "\n".join(
        [
            statements,
            repository.upsert_document_cypher(),
            repository.upsert_relation_cypher(),
            repository.upsert_draft_cypher(),
            repository.upsert_revision_cypher(),
            repository.upsert_display_cypher(),
        ]
    )
    assert "DOCUMENT_RELATION" in cypher
    assert ":Note" not in cypher
    assert ":Chunk" not in cypher
    with pytest.raises(MigrationApplyDisabled):
        apply_management_schema(object())


def test_dry_run_does_not_write():
    plan = plan_migration([], [], ProjectionSnapshot(), [])
    sentinel = {"called": False}

    class Session:
        def execute_read(self, _work):
            sentinel["called"] = True
            raise AssertionError("read was not expected")

        def run(self, *_args, **_kwargs):
            sentinel["called"] = True
            raise AssertionError("write was not expected")

    with pytest.raises(MigrationApplyDisabled, match="migration_apply_disabled"):
        apply_migration(plan, Session())
    with pytest.raises(MigrationApplyDisabled, match="live_migration_write_disabled"):
        apply_migration(plan, Session(), confirm_apply=True, backup_manifest=_manifest())
    with pytest.raises(MigrationApplyDisabled):
        KnowledgeRepository().execute_write(Session(), "MERGE (n:Note {id: $id})")
    with pytest.raises(ReadOnlyQueryError):
        assert_readonly("MATCH (n) SET n.x = 1")
    with pytest.raises(ReadOnlyQueryError):
        run_read(Session(), "CREATE (n:Note {id: 'x'})")
    assert sentinel["called"] is False
    with pytest.raises(MigrationApplyDisabled, match="backup_export_not_confirmed"):
        export_backup(Session(), Path("/tmp/unused.json"))
    with pytest.raises(MigrationApplyDisabled, match="restore_not_confirmed"):
        restore_backup(Session(), Path("/tmp/unused.json"))
    assert sentinel["called"] is False


def _manifest():
    payload = _backup_payload()
    return manifest_from_payload(payload, purpose="evaluation_snapshot")


def _backup_payload() -> dict:
    return {
        "notes": [{"id": "SYN-001", "properties": {"id": "SYN-001", "title": "Synthetic"}}],
        "chunks": [
            {
                "id": "SYN-001::chunk-0",
                "properties": {"id": "SYN-001::chunk-0", "text": "Synthetic"},
                "embedding": [0.1, 0.2],
            }
        ],
        "has_chunk": [{"source_id": "SYN-001", "target_id": "SYN-001::chunk-0", "properties": {}}],
        "semantic_relationships": [],
        "constraints": [{"name": "note_id_unique"}],
        "indexes": [{"name": "portfolio_chunk_embedding"}],
        "management": [],
        "hash_only": False,
    }


def test_backup_rejects_hash_only_and_verifies_full_payload():
    with pytest.raises(ValueError, match="hash_only_backup_rejected"):
        assert_backup_restorable({"hash_only": True})
    payload = _backup_payload()
    manifest = manifest_from_payload(payload, purpose="evaluation_snapshot")
    assert manifest.contains_embeddings is True
    assert verify_restore_payload(manifest, payload) == []
    payload["chunks"][0]["embedding"] = [0.3, 0.4]
    assert "payload_sha256" in verify_restore_payload(manifest, payload)


def test_inventory_report_omits_document_text():
    secret = "person@example.com"

    class Session:
        def execute_read(self, work):
            return work(self)

        def run(self, query, _params=None):
            if "n.title AS title" in query:
                return [
                    {
                        "id": "SYN-001",
                        "type": "projects",
                        "title": "Synthetic",
                        "text": f"Reach {secret}",
                        "visibility": "public",
                        "verified": True,
                        "source": ["fixture"],
                        "verification_scope": "fixture",
                        "approval": None,
                        "retrieval_policy": None,
                        "review_status": None,
                        "stored_content_hash": None,
                        "stored_embedding_input_hash": None,
                        "chunks": [
                            {
                                "text": f"Reach {secret}",
                                "model": "BAAI/bge-m3",
                                "revision": "/Users/example/cache/model",
                                "dim": 1024,
                                "index": 0,
                            }
                        ],
                    }
                ]
            if "CALL db.labels" in query:
                return [{"label": "Note"}, {"label": "Chunk"}]
            if "count(n) AS c" in query or "count(c) AS c" in query or "count(r) AS c" in query:
                return [{"c": 1}]
            if "RETURN n.id AS id" in query and "WHERE" not in query:
                return [{"id": "SYN-001"}]
            if "size(c.embedding)" in query and "min(" in query:
                return [{"chunks": 1, "with_embedding": 1, "min_dim": 1024, "max_dim": 1024}]
            if "c.embedding_model" in query:
                return [{"model": "BAAI/bge-m3", "revision": "/Users/example/cache/model", "c": 1}]
            return []

    report, snapshot = collect_inventory(Session())
    dumped = json.dumps(report.model_dump(mode="json"), ensure_ascii=False)
    assert secret not in dumped
    assert "/Users/example" not in dumped
    assert report.privacy_findings[0].document_id == "SYN-001"
    assert "email_pattern" in report.privacy_findings[0].findings
    assert snapshot.notes[0].embedding_revision.startswith("redacted:")
    assert report.connected is True


def test_removed_or_excluded_projection_is_retained():
    document = _document(retrieval_policy="display_only", document_type="contact")
    policy = {
        "approved_categories": ["휴대전화 번호"],
        "approved_date": "2026-01-01",
        "third_party_handling": "anonymized_only",
        "blocked_note_ids": frozenset(),
        "rag_exclude_note_ids": frozenset(),
    }
    batch = evaluate_publication([document], [], policy)
    plan = plan_migration(
        [document],
        [],
        ProjectionSnapshot(notes=[_projection(document)]),
        batch.decisions,
    )
    row = plan.documents[0]
    assert row.classification == "removed_or_excluded"
    assert row.projection_action == "retain_previous"
    assert row.in_projection is True
