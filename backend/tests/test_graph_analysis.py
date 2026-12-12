from app.ingestion.graph_analysis import find_isolated_note_ids
from app.ingestion.schemas import RelationRecord


def test_isolated_notes_detected():
    rels = [
        RelationRecord(
            source_id="a",
            type="RELATED_TO",
            target_id="b",
            status="source_reviewed",
            basis="x",
        )
    ]
    keys = ["a->RELATED_TO->b"]
    isolated = find_isolated_note_ids(["a", "b", "c"], rels, keys)
    assert isolated == ["c"]


def test_no_isolated_when_all_connected():
    rels = [
        RelationRecord(
            source_id="a",
            type="RELATED_TO",
            target_id="b",
            status="source_reviewed",
            basis="x",
        )
    ]
    keys = ["a->RELATED_TO->b"]
    assert find_isolated_note_ids(["a", "b"], rels, keys) == []