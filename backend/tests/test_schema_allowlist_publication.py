import json
from pathlib import Path

import pytest

from app.ingestion.pipeline import dry_run, load_json
from app.ingestion.schema_allowlist import (
    ALLOWED_NOTE_TYPES,
    ALLOWED_RELATION_TYPES,
    NOTE_TYPE_TO_DEFAULT_PUBLICATION_CATEGORIES,
    RAG_FORBIDDEN_PUBLICATION_CATEGORIES,
)
from app.ingestion.publication_policy import PublicationPolicyError, load_publication_policy
from app.ingestion.validate import validate_document

FIXTURES = Path(__file__).parent / "fixtures"
POLICY = FIXTURES / "ingestion_policy.json"
PUB_LEGACY = FIXTURES / "publication_policy_legacy.json"
PUB_MODERN = FIXTURES / "publication_policy_modern.json"


def _synthetic_note(note_type: str, note_id: str | None = None) -> dict:
    nid = note_id or f"note-{note_type}"
    return {
        "id": nid,
        "type": note_type,
        "title": f"Synthetic {note_type}",
        "source": ["fixture"],
        "visibility": "public",
        "verified": True,
        "verification_scope": "fixture",
        "text": "Synthetic body without personal identifiers.",
        "source_path": f"fixture/{note_type}.md",
    }


def _synthetic_doc(notes: list[dict], relations: list[dict] | None = None) -> dict:
    return {
        "schema_version": "0.3.0-test",
        "notes": notes,
        "relations": relations or [],
    }


@pytest.mark.parametrize("note_type", sorted(ALLOWED_NOTE_TYPES))
def test_each_schema_note_type_allowed(note_type: str):
    raw = _synthetic_doc([_synthetic_note(note_type)])
    _, report = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_LEGACY),
    )
    assert f"note-{note_type}" in report.eligible_note_ids, report.warnings


@pytest.mark.parametrize("rel_type", sorted(ALLOWED_RELATION_TYPES))
def test_each_schema_relation_type_allowed(rel_type: str):
    raw = _synthetic_doc(
        [
            _synthetic_note("projects", "note-a"),
            _synthetic_note("skills", "note-b"),
        ],
        [
            {
                "source_id": "note-a",
                "type": rel_type,
                "target_id": "note-b",
                "status": "source_reviewed",
                "basis": "fixture",
            }
        ],
    )
    _, report = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_LEGACY),
    )
    assert report.ok is True
    assert len(report.eligible_relation_ids) == 1


def test_unknown_note_type_rejected():
    raw = _synthetic_doc([_synthetic_note("unsupported_type")])
    _, report = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_LEGACY),
    )
    assert report.eligible_note_ids == []
    assert any("note_type_not_allowed" in w for w in report.warnings)


def test_unknown_relation_type_rejected():
    raw = _synthetic_doc(
        [_synthetic_note("projects", "note-a"), _synthetic_note("skills", "note-b")],
        [
            {
                "source_id": "note-a",
                "type": "NOT_A_REAL_REL",
                "target_id": "note-b",
                "status": "source_reviewed",
                "basis": "fixture",
            }
        ],
    )
    _, report = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_LEGACY),
    )
    assert report.ok is False
    assert any("invalid_relation_type" in e for e in report.errors)


def test_legacy_publication_policy_without_optional_fields():
    pub = load_publication_policy(str(PUB_LEGACY))
    assert pub["publication_approved_note_types"] is None
    raw = _synthetic_doc([_synthetic_note("career")])
    _, report = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_LEGACY),
    )
    assert report.eligible_note_ids == ["note-career"]


def test_modern_publication_policy_does_not_filter_schema_types():
    pub = load_publication_policy(str(PUB_MODERN))
    assert pub["publication_approved_note_types"] is None
    assert len(pub["approved_categories"] or []) >= 1
    raw = _synthetic_doc([_synthetic_note("projects")])
    _, report = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_MODERN),
    )
    assert report.eligible_note_ids == ["note-projects"]


def test_publication_category_does_not_override_visibility():
    raw = _synthetic_doc(
        [
            {
                **_synthetic_note("career"),
                "visibility": "private",
            }
        ]
    )
    _, report = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_MODERN),
    )
    assert report.eligible_note_ids == []
    assert any("visibility_not_public" in w for w in report.warnings)


def test_contact_and_photo_notes_excluded_from_rag():
    raw = _synthetic_doc(
        [
            _synthetic_note("profile", "note-contact"),
            _synthetic_note("profile", "note-contact-photo"),
        ]
    )
    _, report = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_MODERN),
    )
    assert report.eligible_note_ids == []


def test_verified_false_excluded():
    raw = _synthetic_doc(
        [{**_synthetic_note("skills"), "verified": False}],
    )
    _, report = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_LEGACY),
    )
    assert any("not_verified" in w for w in report.warnings)


def test_pii_excluded():
    raw = _synthetic_doc(
        [
            {
                **_synthetic_note("skills"),
                "text": "Reach me at person@example.com for info.",
            }
        ],
    )
    _, report = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_LEGACY),
    )
    assert report.eligible_note_ids == []
    assert report.pii_findings


def test_relation_endpoint_not_eligible():
    raw = _synthetic_doc(
        [
            _synthetic_note("projects", "note-a"),
            {**_synthetic_note("skills", "note-b"), "visibility": "private"},
        ],
        [
            {
                "source_id": "note-a",
                "type": "RELATED_TO",
                "target_id": "note-b",
                "status": "source_reviewed",
                "basis": "fixture",
            }
        ],
    )
    _, report = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_LEGACY),
    )
    assert report.eligible_relation_ids == []
    assert any("endpoint_not_eligible" in w for w in report.warnings)


def test_explicit_publication_policy_path_required_when_missing(tmp_path: Path):
    missing = tmp_path / "missing_publication.json"
    _, report = validate_document(
        _synthetic_doc([_synthetic_note("career")]),
        policy_path=str(POLICY),
        publication_policy_path=str(missing),
    )
    assert report.ok is False
    assert any("publication_policy_not_found" in e for e in report.errors)


def test_portfolio_style_categories_load_without_note_type_filter():
    modern = load_publication_policy(str(PUB_MODERN))
    assert "휴대전화 번호" in (modern["approved_categories"] or [])
    assert modern["publication_approved_note_types"] is None


def test_reference_note_type_category_mapping_is_explicit():
    assert set(NOTE_TYPE_TO_DEFAULT_PUBLICATION_CATEGORIES) == set(ALLOWED_NOTE_TYPES)
    assert "이메일" in RAG_FORBIDDEN_PUBLICATION_CATEGORIES


def test_existing_chunking_dry_run_fixture_unchanged(tmp_path: Path):
    summary = dry_run(
        FIXTURES / "sample_rag_valid.json",
        strategy="structure",
        policy_path=POLICY,
        publication_policy_path=PUB_LEGACY,
    )
    assert summary.ok is True
    assert summary.eligible_notes == 2
    assert summary.eligible_relations == 1