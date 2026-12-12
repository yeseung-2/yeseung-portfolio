from pathlib import Path

from app.ingestion.chunking import chunk_notes_markdown_headings
from app.ingestion.pipeline import load_json
from app.ingestion.schemas import NoteRecord
from app.ingestion.validate import validate_document

FIXTURES = Path(__file__).parent / "fixtures"
POLICY = FIXTURES / "ingestion_policy.json"
PUB_LEGACY = FIXTURES / "publication_policy_legacy.json"


def test_source_string_normalized():
    raw = load_json(FIXTURES / "sample_rag_valid.json")
    doc, _ = validate_document(
        raw,
        policy_path=str(POLICY),
        publication_policy_path=str(PUB_LEGACY),
    )
    note = next(n for n in doc.notes if n.id == "note-public-1")
    assert isinstance(note.source, list)
    assert len(note.source) >= 1


def test_source_list_normalized():
    note = NoteRecord(
        id="x",
        type="projects",
        title="t",
        source=["a", "b"],
        visibility="public",
        verified=True,
        verification_scope="internal",
        text="body",
        source_path="p",
    )
    assert note.source == ["a", "b"]


def test_markdown_heading_chunks():
    note = NoteRecord(
        id="md-1",
        type="projects",
        title="Root",
        source=["src"],
        visibility="public",
        verified=True,
        verification_scope="internal",
        text="## Alpha\n\nLine one.\n\n## Beta\n\nLine two.",
        source_path="p",
    )
    result = chunk_notes_markdown_headings([note])
    assert len(result.chunks) == 2
    assert result.chunks[0].note_id == "md-1"