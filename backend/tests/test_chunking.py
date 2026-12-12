from pathlib import Path

from app.ingestion.chunking import apply_chunk_strategy, chunk_notes_structure
from app.ingestion.pipeline import load_json
from app.ingestion.validate import filter_eligible_notes, validate_document

FIXTURES = Path(__file__).parent / "fixtures"
POLICY = FIXTURES / "ingestion_policy.json"
PUB_LEGACY = FIXTURES / "publication_policy_legacy.json"


class _FakeTokenizer:
    def encode(self, text: str, add_special_tokens: bool = True) -> list[int]:
        return text.split()

    def decode(self, ids: list[int], skip_special_tokens: bool = True) -> str:
        return " ".join(ids)


def _notes():
    raw = load_json(FIXTURES / "sample_rag_valid.json")
    doc, report = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_LEGACY),
    )
    return filter_eligible_notes(doc, report)


def test_structure_one_chunk_per_note():
    notes = _notes()
    result = apply_chunk_strategy(notes, "structure")
    assert len(result.chunks) == len(notes)
    assert result.chunks[0].note_id == notes[0].id


def test_recursive_splits_when_over_limit():
    notes = _notes()
    notes[0].text = " ".join(["word"] * 200)
    enc = _FakeTokenizer()
    result = apply_chunk_strategy(
        notes, "recursive_128_20", encode=enc.encode, decode=enc.decode
    )
    assert notes[0].id in result.split_note_ids
    assert len(result.chunks) > len(notes)