from app.ingestion.change_detection import (
    NoteManifestEntry,
    SyncManifest,
    diff_manifest,
    note_content_hash,
)


def test_content_hash_stable():
    h1 = note_content_hash("Title", "Body")
    h2 = note_content_hash("Title", "Body")
    assert h1 == h2


def test_diff_detects_new_and_deleted():
    old = SyncManifest(
        schema_version="1",
        notes={"a": NoteManifestEntry("a", "h1", "m1", "public", True)},
    )
    new = SyncManifest(
        schema_version="1",
        notes={"b": NoteManifestEntry("b", "h2", "m2", "public", True)},
    )
    changes = diff_manifest(old, new)
    assert changes.new_note_ids == ["b"]
    assert changes.deleted_note_ids == ["a"]