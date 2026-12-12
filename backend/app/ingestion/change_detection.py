from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def note_content_hash(title: str, text: str) -> str:
    payload = f"{title.strip()}\n---\n{text.strip()}"
    return _sha256_text(payload)


def note_metadata_hash(metadata: dict[str, Any]) -> str:
    canonical = json.dumps(metadata, sort_keys=True, ensure_ascii=False)
    return _sha256_text(canonical)


def embedding_hash(vector: list[float]) -> str:
    payload = ",".join(f"{v:.8f}" for v in vector)
    return _sha256_text(payload)


def relations_fingerprint(relations: list[dict[str, Any]]) -> str:
    normalized = sorted(
        (
            f"{r.get('source_id')}|{r.get('type')}|{r.get('target_id')}|"
            f"{r.get('status')}|{r.get('basis', '')}"
            for r in relations
        )
    )
    return _sha256_text("\n".join(normalized))


@dataclass
class NoteManifestEntry:
    note_id: str
    content_hash: str
    metadata_hash: str
    visibility: str
    verified: bool


@dataclass
class SyncManifest:
    schema_version: str
    notes: dict[str, NoteManifestEntry] = field(default_factory=dict)
    relations_fingerprint: str = ""
    embedding_model: str | None = None
    chunking_strategy: str | None = None


@dataclass
class ChangeSet:
    new_note_ids: list[str] = field(default_factory=list)
    deleted_note_ids: list[str] = field(default_factory=list)
    content_changed_ids: list[str] = field(default_factory=list)
    metadata_changed_ids: list[str] = field(default_factory=list)
    visibility_changed_ids: list[str] = field(default_factory=list)
    relations_changed: bool = False
    unchanged_note_ids: list[str] = field(default_factory=list)


def diff_manifest(old: SyncManifest | None, new: SyncManifest) -> ChangeSet:
    changes = ChangeSet()
    if old is None:
        changes.new_note_ids = sorted(new.notes.keys())
        changes.relations_changed = bool(new.relations_fingerprint)
        return changes

    old_ids = set(old.notes)
    new_ids = set(new.notes)
    changes.new_note_ids = sorted(new_ids - old_ids)
    changes.deleted_note_ids = sorted(old_ids - new_ids)
    changes.relations_changed = old.relations_fingerprint != new.relations_fingerprint

    for nid in sorted(old_ids & new_ids):
        o = old.notes[nid]
        n = new.notes[nid]
        if o.visibility != n.visibility or o.verified != n.verified:
            changes.visibility_changed_ids.append(nid)
        if o.content_hash != n.content_hash:
            changes.content_changed_ids.append(nid)
        elif o.metadata_hash != n.metadata_hash:
            changes.metadata_changed_ids.append(nid)
        else:
            changes.unchanged_note_ids.append(nid)

    return changes