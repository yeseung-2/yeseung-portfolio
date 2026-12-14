"""Offline tests for legacy adaptation, sanitizing, apply, and restore."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.embedding import MODEL_ID
from app.ingestion.schema_allowlist import (
    ALLOWED_RELATION_TYPES,
    MANAGEMENT_ONLY_RELATION_TYPES,
    NOTE_TYPE_TO_DEFAULT_PUBLICATION_CATEGORIES,
)
from app.knowledge.apply_engine import OfflineStore, execute_offline_migration
from app.knowledge.backup import restore_backup
from app.knowledge.errors import MigrationApplyDisabled
from app.knowledge.hashing import embedding_input_hash, embedding_input_text, hash_precomposed_embedding_input
from app.knowledge.importer import import_vault
from app.knowledge.legacy import (
    ApprovedMigrationManifest,
    ReviewSelection,
    adapt_document,
    assess_vector_reuse,
    display_publishable,
    rag_publishable,
    review_corpus,
    source_fingerprint,
    write_legacy_manifest,
)
from app.knowledge.migration import apply_migration
from app.knowledge.models import MigrationPlan, ProjectionNote, ProjectionSnapshot, build_knowledge_document, build_relation
from app.knowledge.restore_engine import restore_offline, verify_offline_restore
from app.knowledge.sanitizer import sanitize_retrieval_body, strip_linked_notes_section

POLICY = {
    "approved_categories": ["프로젝트 상세 내용", "실명 및 영문명"],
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
        body="Synthetic body.\n\n## 연결 노트\n- [[SYN-002]] 부가 설명",
        source="fixture",
        visibility="public",
        verified=True,
        review_status="source_reviewed",
        approval="approved_2026-01-01",
        verification_scope="fixture",
        retrieval_policy="rag",
        publication_categories=None,
        third_party=None,
    )
    fields.update(overrides)
    return build_knowledge_document(**fields)


def _pair():
    first = _document()
    second = _document(
        document_id="SYN-002",
        body="Second body.",
    )
    relation = build_relation(
        source_id="SYN-001",
        relation_type="RELATED_TO",
        target_id="SYN-002",
        status="source_reviewed",
        basis="explicit",
    )
    return first, second, relation


def _projection(document, **overrides) -> ProjectionNote:
    stripped = strip_linked_notes_section(document.body)
    digest = embedding_input_hash(document.title, stripped)
    payload = dict(
        note_id=document.id,
        note_type=document.type,
        content_hash=document.content_hash,
        embedding_input_hash=digest,
        chunk_embedding_input_hash=digest,
        chunk_count=1,
        embedding_model=MODEL_ID,
        embedding_revision=MODEL_ID,
        embedding_dim=1024,
        legacy=True,
    )
    payload.update(overrides)
    return ProjectionNote(**payload)


def _manifest(documents, relations, notes, selections):
    from app.knowledge.legacy import projection_fingerprint

    return ApprovedMigrationManifest(
        source_fingerprint=source_fingerprint(documents, relations),
        projection_fingerprint=projection_fingerprint(notes),
        selections=selections,
    )


def _selection(record):
    return ReviewSelection(
        document_id=record.document_id,
        accepted_decisions=list(record.required_decisions),
    )


def test_legacy_yaml_conversion_preserves_fields_and_does_not_edit_source(tmp_path: Path):
    body = "Synthetic body.\n"
    meta = {
        "id": "SYN-001",
        "type": "projects",
        "title": "Synthetic title",
        "visibility": "public",
        "verified": True,
        "status": "source_reviewed",
        "approval": "approved_2026-01-01",
        "source": "fixture",
        "verification_scope": "fixture",
        "retrieval_policy": "rag",
        "relations": [],
    }
    path = tmp_path / "01_Projects" / "note.md"
    path.parent.mkdir(parents=True)
    original = "---\n" + __import__("yaml").safe_dump(meta, allow_unicode=True, sort_keys=True) + "---\n" + body
    path.write_text(original, encoding="utf-8")
    imported = import_vault(tmp_path)
    document = imported.documents[0]
    before = (document.publication_categories, document.third_party, document.approval)
    record = adapt_document(document, POLICY, relation_ids=set())
    assert path.read_text(encoding="utf-8") == original
    assert document.publication_categories == before[0]
    assert document.third_party is None
    assert document.approval == before[2]
    assert record.legacy_approval == "approved_2026-01-01"
    assert record.admin_publication_approval is None
    assert record.third_party is None
    assert record.publication_categories_confirmed is False
    assert record.publication_category_candidates == sorted(
        NOTE_TYPE_TO_DEFAULT_PUBLICATION_CATEGORIES["projects"]
    )
    assert "legacy_approval_and_new_policy_met" not in record.review_reasons


def test_ungrounded_public_approval_is_blocked():
    document = _document(approval="not_approved", verified=False, review_status="review_pending")
    record = adapt_document(document, POLICY, relation_ids=set())
    assert "review_pending" in record.review_reasons
    assert rag_publishable(record, _selection(record)) is False
    with pytest.raises(ValidationError):
        ApprovedMigrationManifest.model_validate(
            {
                "source_fingerprint": "a" * 64,
                "projection_fingerprint": "b" * 64,
                "approve_all": True,
                "selections": [],
            }
        )


def test_missing_third_party_attestation_is_not_invented():
    document = _document()
    record = adapt_document(document, POLICY, relation_ids=set())
    assert record.third_party is None
    assert "third_party_anonymization_review" in record.review_reasons
    partial = ReviewSelection(
        document_id=record.document_id,
        accepted_decisions=["confirm_publication_categories"],
    )
    assert rag_publishable(record, partial) is False


def test_linked_notes_section_matches_existing_rag_body():
    document = _document()
    rag_text = "Synthetic body."
    assert strip_linked_notes_section(document.body) == rag_text
    assert embedding_input_hash(document.title, rag_text) == hash_precomposed_embedding_input(
        embedding_input_text(document.title, rag_text)
    )
    changed = _document(body="Synthetic body. changed")
    assert embedding_input_hash(document.title, rag_text) != embedding_input_hash(
        changed.title, strip_linked_notes_section(changed.body)
    )


def test_date_of_birth_is_removed_from_retrieval_body_only():
    original = "경력 요약\n생년월일: 1900-01-01\n이후 문장"
    sanitized, codes = sanitize_retrieval_body(original)
    assert original.startswith("경력 요약")
    assert "date_of_birth" in codes
    assert "생년월일" not in sanitized
    assert "이후 문장" in sanitized
    assert "민감한 서술" in sanitize_retrieval_body("민감한 서술")[0]


def test_management_relations_stay_out_of_the_rag_allowlist():
    assert MANAGEMENT_ONLY_RELATION_TYPES.isdisjoint(ALLOWED_RELATION_TYPES)
    first, second, kept = _pair()
    contact = build_relation(
        source_id="SYN-001",
        relation_type="CONTACT_OF",
        target_id="SYN-002",
        status="source_reviewed",
        basis="explicit",
    )
    records, relations = review_corpus([first, second], [kept, contact], POLICY)
    by_key = {item.relation_key: item for item in relations}
    assert by_key[contact.relation_key].placement == "management_only"
    assert "management_only_type" in by_key[contact.relation_key].reasons
    assert by_key[kept.relation_key].placement == "management_only"
    assert records


def test_offline_apply_reuses_chunks_and_removes_search_data():
    first, second, kept = _pair()
    private = _document(
        document_id="SYN-PRIVATE",
        document_type="private",
        visibility="private",
        approval="not_approved",
        verified=False,
        review_status="review_pending",
        retrieval_policy="excluded",
        body="Private body.",
    )
    display = _document(
        document_id="SYN-DISPLAY",
        document_type="contact",
        retrieval_policy="display_only",
        body="이메일 person@example.com",
    )
    old = build_relation(
        source_id="SYN-001",
        relation_type="ELABORATES",
        target_id="SYN-002",
        status="source_reviewed",
        basis="previous",
    )
    documents = [first, second, private, display]
    relations = [kept]
    records, _stored = review_corpus(documents, relations, POLICY)
    notes = [_projection(first), _projection(second)]
    manifest = _manifest(
        documents,
        relations,
        notes,
        [_selection(item) for item in records if item.document_id in {"SYN-001", "SYN-002", "SYN-DISPLAY"}],
    )
    store = OfflineStore()
    store.notes["SYN-PRIVATE"] = {"id": "SYN-PRIVATE", "text": "old"}
    store.chunks["SYN-PRIVATE::chunk-0"] = {
        "id": "SYN-PRIVATE::chunk-0",
        "note_id": "SYN-PRIVATE",
        "text": "old",
        "embedding": [0.3],
    }
    store.has_chunk[("SYN-PRIVATE", "SYN-PRIVATE::chunk-0")] = {}
    store.chunks["SYN-001::chunk-1"] = {
        "id": "SYN-001::chunk-1",
        "note_id": "SYN-001",
        "text": "stale",
        "embedding": [0.4],
    }
    store.semantic[old.relation_key] = {
        "source_id": "SYN-001",
        "target_id": "SYN-002",
        "relation_type": "ELABORATES",
        "status": "source_reviewed",
        "basis_hash": old.basis_hash,
    }
    calls = {"count": 0}

    def embedder(document_id: str) -> list[float]:
        calls["count"] += 1
        return [float(len(document_id))]

    reuse = assess_vector_reuse(
        documents,
        [
            {"id": "SYN-001", "title": first.title, "text": "Synthetic body."},
            {"id": "SYN-002", "title": second.title, "text": "Second body."},
        ],
        notes,
    )
    result = execute_offline_migration(
        store,
        documents,
        relations,
        records,
        manifest,
        source_fingerprint=manifest.source_fingerprint,
        projection_fingerprint=manifest.projection_fingerprint,
        reuse=reuse,
        embedder=embedder,
    )
    assert result["live_writes"] == 0
    assert "SYN-PRIVATE" not in store.notes
    assert "SYN-PRIVATE::chunk-0" not in store.chunks
    assert "SYN-001::chunk-1" not in store.chunks
    assert old.relation_key not in store.semantic
    assert kept.relation_key in store.semantic
    assert kept.relation_key in store.document_relations
    assert store.display["SYN-DISPLAY"]["body"] is None
    assert "SYN-DISPLAY" not in store.notes
    assert "person@example.com" not in store.notes["SYN-001"]["text"]
    assert calls["count"] == 2
    execute_offline_migration(
        store,
        documents,
        relations,
        records,
        manifest,
        source_fingerprint=manifest.source_fingerprint,
        projection_fingerprint=manifest.projection_fingerprint,
        reuse=reuse,
        embedder=embedder,
    )
    assert calls["count"] == 2
    assert len(store.notes) == 2
    assert len([key for key in store.semantic if key == kept.relation_key]) == 1


def test_contact_relation_is_management_only_after_publish():
    first, second, _kept = _pair()
    contact = build_relation(
        source_id="SYN-001",
        relation_type="CONTACT_OF",
        target_id="SYN-002",
        status="source_reviewed",
        basis="explicit",
    )
    documents = [first, second]
    records, _stored = review_corpus(documents, [contact], POLICY)
    notes = [_projection(first), _projection(second)]
    manifest = _manifest(documents, [contact], notes, [_selection(item) for item in records])
    store = OfflineStore()

    def embedder(_document_id: str) -> list[float]:
        return [1.0]

    execute_offline_migration(
        store,
        documents,
        [contact],
        records,
        manifest,
        source_fingerprint=manifest.source_fingerprint,
        projection_fingerprint=manifest.projection_fingerprint,
        reuse=assess_vector_reuse(
            documents,
            [
                {"id": "SYN-001", "title": first.title, "text": "Synthetic body."},
                {"id": "SYN-002", "title": second.title, "text": "Second body."},
            ],
            notes,
        ),
        embedder=embedder,
    )
    assert contact.relation_key in store.document_relations
    assert contact.relation_key not in store.semantic


def test_transaction_failure_rolls_back_and_drift_does_not_write():
    first, second, kept = _pair()
    documents = [first, second]
    records, _stored = review_corpus(documents, [kept], POLICY)
    notes = [_projection(first), _projection(second)]
    manifest = _manifest(documents, [kept], notes, [_selection(item) for item in records])
    store = OfflineStore()
    store.notes["SYN-009"] = {"id": "SYN-009"}
    store.fail_after = 1
    with pytest.raises(RuntimeError, match="injected_write_failure"):
        execute_offline_migration(
            store,
            documents,
            [kept],
            records,
            manifest,
            source_fingerprint=manifest.source_fingerprint,
            projection_fingerprint=manifest.projection_fingerprint,
            reuse=[],
            embedder=lambda _document_id: [1.0],
        )
    assert store.notes == {"SYN-009": {"id": "SYN-009"}}
    assert store.schema["applied"] is False
    drifted = manifest.model_copy(update={"source_fingerprint": "0" * 64})
    with pytest.raises(MigrationApplyDisabled, match="source_drift"):
        execute_offline_migration(
            store,
            documents,
            [kept],
            records,
            drifted,
            source_fingerprint=manifest.source_fingerprint,
            projection_fingerprint=manifest.projection_fingerprint,
            reuse=[],
            embedder=lambda _document_id: [1.0],
        )
    assert list(store.notes) == ["SYN-009"]
    with pytest.raises(MigrationApplyDisabled, match="evaluation_snapshot_required"):
        apply_migration(MigrationPlan(), object(), confirm_apply=True)


def test_backup_and_restore_round_trip_on_the_offline_store(tmp_path: Path):
    store = OfflineStore()
    store.notes["SYN-001"] = {"id": "SYN-001", "title": "Synthetic", "text": "Synthetic body."}
    store.chunks["SYN-001::chunk-0"] = {
        "id": "SYN-001::chunk-0",
        "note_id": "SYN-001",
        "text": "Synthetic title\n\nSynthetic body.",
        "embedding": [0.25, 0.5],
    }
    store.has_chunk[("SYN-001", "SYN-001::chunk-0")] = {"type": "HAS_CHUNK"}
    store.semantic["SYN-001|RELATED_TO|SYN-002"] = {
        "source_id": "SYN-001",
        "target_id": "SYN-002",
        "relation_type": "RELATED_TO",
        "status": "source_reviewed",
        "basis_hash": "abc",
    }
    store.documents["SYN-001"] = {"id": "SYN-001", "legacy_approval": "approved_2026-01-01"}
    store.schema = {"applied": True, "statements": ["CREATE CONSTRAINT knowledge_document_id"]}
    payload = store.export_state()
    store.notes["SYN-001"]["text"] = "mutated"
    store.chunks["SYN-001::chunk-0"]["embedding"] = [9.0]
    restore_offline(store, payload)
    assert verify_offline_restore(store, payload) == []
    assert store.chunks["SYN-001::chunk-0"]["embedding"] == [0.25, 0.5]
    assert store.schema["statements"] == ["CREATE CONSTRAINT knowledge_document_id"]
    with pytest.raises(MigrationApplyDisabled, match="live_restore_disabled"):
        restore_offline(store, payload, live_session=object())
    with pytest.raises(MigrationApplyDisabled, match="restore_not_confirmed"):
        restore_backup(object(), tmp_path / "unused.json")
    with pytest.raises(MigrationApplyDisabled, match="evaluation_snapshot_overwrite_refused"):
        write_legacy_manifest(tmp_path / "evaluation-snapshot.json", {"ok": True})


def test_reuse_separates_possible_and_definitive_without_loading_a_model():
    document = _document(body="Synthetic body.")
    rag = [{"id": document.id, "title": document.title, "text": "Synthetic body."}]
    possible = assess_vector_reuse([document], rag, [_projection(document)])
    assert possible[0].disposition == "possible_reuse"
    assert "revision_metadata_insufficient" in possible[0].reasons
    definitive_note = _projection(document, embedding_revision="weights-2026-01")
    definitive = assess_vector_reuse(
        [document],
        rag,
        [definitive_note],
        expected_weight_revision="weights-2026-01",
    )
    assert definitive[0].disposition == "definitive_reuse"
    dob = _document(body="경력 요약\n생년월일: 1900-01-01\n이후 문장")
    reembed = assess_vector_reuse(
        [dob],
        [{"id": dob.id, "title": dob.title, "text": strip_linked_notes_section(dob.body)}],
        [_projection(dob)],
    )
    assert reembed[0].disposition == "reembed"
    assert "pii_removal_changes_embedding_input" in reembed[0].reasons


def test_display_selection_does_not_promote_pending_or_private_rows():
    pending = _document(
        document_id="SYN-PENDING",
        verified=False,
        review_status="review_pending",
        approval=None,
    )
    record = adapt_document(pending, POLICY, relation_ids=set())
    assert display_publishable(record, _selection(record)) is False
    assert rag_publishable(record, _selection(record)) is False
