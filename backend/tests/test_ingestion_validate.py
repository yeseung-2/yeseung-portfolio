import json
from pathlib import Path

import pytest

from app.ingestion.pipeline import dry_run, load_json
from app.ingestion.validate import validate_document
from app.ingestion.schemas import ValidationReport

FIXTURES = Path(__file__).parent / "fixtures"
POLICY = FIXTURES / "ingestion_policy.json"
PUB_LEGACY = FIXTURES / "publication_policy_legacy.json"


def test_valid_fixture_eligible_counts():
    raw = load_json(FIXTURES / "sample_rag_valid.json")
    doc, report = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_LEGACY),
    )
    assert doc is not None
    assert report.ok is True
    assert set(report.eligible_note_ids) == {"note-public-1", "note-public-2"}
    assert len(report.eligible_relation_ids) == 1


def test_private_note_excluded():
    raw = load_json(FIXTURES / "sample_rag_valid.json")
    _, report = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_LEGACY),
    )
    assert "note-private-1" in report.excluded_note_ids


def test_invalid_relation_type_fails():
    raw = load_json(FIXTURES / "sample_rag.json")
    _, report = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_LEGACY),
    )
    assert report.ok is False
    assert any("invalid_relation_type" in e for e in report.errors)


def test_duplicate_id():
    raw = load_json(FIXTURES / "sample_rag_valid.json")
    raw["notes"].append(json.loads(json.dumps(raw["notes"][0])))
    _, report = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_LEGACY),
    )
    assert report.ok is False


def test_dangling_relation():
    raw = load_json(FIXTURES / "sample_rag_valid.json")
    raw["relations"].append(
        {
            "source_id": "note-public-1",
            "type": "RELATED_TO",
            "target_id": "missing-id",
            "status": "source_reviewed",
            "basis": "x",
        }
    )
    _, report = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_LEGACY),
    )
    assert report.ok is False


def test_dry_run_no_embedding(tmp_path):
    data = FIXTURES / "sample_rag_valid.json"
    summary = dry_run(
        data,
        strategy="structure",
        policy_path=POLICY,
        publication_policy_path=PUB_LEGACY,
    )
    assert summary.ok is True
    assert summary.eligible_notes == 2
    assert summary.expected_chunks == 2


def test_schema_validation_error():
    doc, report = validate_document(
        {"notes": []},
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_LEGACY),
    )
    assert doc is None
    assert report.ok is False