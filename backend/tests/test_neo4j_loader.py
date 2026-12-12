from unittest.mock import MagicMock

import pytest

from app.ingestion.neo4j_loader import Neo4jIngestVerifier, assert_safe_relation_type, verify_ingest
def test_assert_safe_relation_type():
    allowed = frozenset({"RELATED_TO"})
    assert assert_safe_relation_type("RELATED_TO", allowed) == "RELATED_TO"


def test_unsafe_relation_type_rejected():
    allowed = frozenset({"RELATED_TO"})
    with pytest.raises(ValueError):
        assert_safe_relation_type("RELATED_TO; DROP", allowed)


def test_verify_ingest_counts_by_ids():
    session = MagicMock()

    def run_side_effect(query, **kwargs):
        result = MagicMock()
        if "MATCH (n:Note)" in query:
            result.single.return_value = {"c": 2}
        elif "MATCH (c:Chunk)" in query:
            result.single.return_value = {"c": 2}
        elif ":HAS_CHUNK" in query:
            result.single.return_value = {"c": 2}
        elif "type(r) <> 'HAS_CHUNK'" in query:
            result.single.return_value = {"c": 1}
        else:
            result.single.return_value = {"c": 0}
        return result

    session.run.side_effect = run_side_effect
    verifier = Neo4jIngestVerifier(
        2, 2, 1, note_ids=["a", "b"], chunk_ids=["c1", "c2"]
    )
    out = verify_ingest(session, verifier)
    assert out["ok"] is True