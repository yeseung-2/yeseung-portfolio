"""Offline migration apply.

``apply_migration`` still refuses a live Neo4j session. This module applies
an approved manifest to an in-memory store. It reconciles documents, chunks,
and relations. It does not delete and reload the whole graph, and it does not
load an embedding model.
"""

from __future__ import annotations

import copy
from typing import Any, Callable

from app.knowledge.errors import MigrationApplyDisabled
from app.knowledge.hashing import embedding_input_hash
from app.knowledge.legacy import (
    ApprovedMigrationManifest,
    LegacyDocumentRecord,
    ReviewSelection,
    VectorReuseAssessment,
    display_publishable,
    rag_publishable,
)
from app.knowledge.models import DocumentRelation, KnowledgeDocument
from app.knowledge.sanitizer import sanitize_retrieval_body
from app.knowledge.schema import management_schema_statements

Embedder = Callable[[str], list[float]]


class OfflineStore:
    """Synthetic graph used by apply and restore tests."""

    def __init__(self) -> None:
        self.notes: dict[str, dict[str, Any]] = {}
        self.chunks: dict[str, dict[str, Any]] = {}
        self.has_chunk: dict[tuple[str, str], dict[str, Any]] = {}
        self.semantic: dict[str, dict[str, Any]] = {}
        self.documents: dict[str, dict[str, Any]] = {}
        self.document_relations: dict[str, dict[str, Any]] = {}
        self.display: dict[str, dict[str, Any]] = {}
        self.schema: dict[str, Any] = {"applied": False, "statements": []}
        self.history: list[str] = []
        self.fail_after: int | None = None
        self._snapshot: dict[str, Any] | None = None
        self._writes = 0

    def export_state(self) -> dict[str, Any]:
        return {
            "notes": copy.deepcopy(self.notes),
            "chunks": copy.deepcopy(self.chunks),
            "has_chunk": {f"{src}|{dst}": props for (src, dst), props in self.has_chunk.items()},
            "semantic_relationships": copy.deepcopy(self.semantic),
            "management_documents": copy.deepcopy(self.documents),
            "management_relations": copy.deepcopy(self.document_relations),
            "display": copy.deepcopy(self.display),
            "schema": copy.deepcopy(self.schema),
            "history": list(self.history),
        }

    def begin(self) -> None:
        self._snapshot = self.export_state()
        self._writes = 0

    def rollback(self) -> None:
        if self._snapshot is None:
            return
        self.load_state(self._snapshot)
        self._snapshot = None

    def commit(self) -> None:
        self._snapshot = None

    def load_state(self, state: dict[str, Any]) -> None:
        self.notes = copy.deepcopy(state.get("notes") or {})
        self.chunks = copy.deepcopy(state.get("chunks") or {})
        self.has_chunk = {}
        for key, props in (state.get("has_chunk") or {}).items():
            source, _, target = str(key).partition("|")
            self.has_chunk[(source, target)] = copy.deepcopy(props)
        self.semantic = copy.deepcopy(state.get("semantic_relationships") or {})
        self.documents = copy.deepcopy(state.get("management_documents") or {})
        self.document_relations = copy.deepcopy(state.get("management_relations") or {})
        self.display = copy.deepcopy(state.get("display") or {})
        self.schema = copy.deepcopy(state.get("schema") or {"applied": False, "statements": []})
        self.history = list(state.get("history") or [])

    def _touch(self) -> None:
        self._writes += 1
        if self.fail_after is not None and self._writes >= self.fail_after:
            raise RuntimeError("injected_write_failure")


def _selection_map(manifest: ApprovedMigrationManifest) -> dict[str, ReviewSelection]:
    return {item.document_id: item for item in manifest.selections}


def _chunk_id(note_id: str) -> str:
    return f"{note_id}::chunk-0"


def _remove_search(store: OfflineStore, note_id: str) -> None:
    store._touch()
    store.notes.pop(note_id, None)
    stale = [chunk_id for chunk_id, chunk in store.chunks.items() if chunk.get("note_id") == note_id]
    for chunk_id in stale:
        store.chunks.pop(chunk_id, None)
    store.has_chunk = {
        key: value for key, value in store.has_chunk.items() if key[0] != note_id and key[1] not in stale
    }
    store.semantic = {
        key: value
        for key, value in store.semantic.items()
        if value.get("source_id") != note_id and value.get("target_id") != note_id
    }


def _upsert_chunk(
    store: OfflineStore,
    note_id: str,
    text: str,
    embedding: list[float],
    *,
    reuse: bool,
    embedding_input_hash: str,
) -> None:
    chunk_id = _chunk_id(note_id)
    store._touch()
    stale = [
        existing
        for existing, chunk in store.chunks.items()
        if chunk.get("note_id") == note_id and existing != chunk_id
    ]
    for existing in stale:
        store.chunks.pop(existing, None)
        store.has_chunk.pop((note_id, existing), None)
    store.chunks[chunk_id] = {
        "id": chunk_id,
        "note_id": note_id,
        "text": text,
        "embedding": list(embedding),
        "embedding_input_hash": embedding_input_hash,
        "reused": reuse,
    }
    store.has_chunk[(note_id, chunk_id)] = {"type": "HAS_CHUNK"}


def _desired_relations(
    relations: list[DocumentRelation],
    published: set[str],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    semantic: dict[str, dict[str, Any]] = {}
    management: dict[str, dict[str, Any]] = {}
    for relation in relations:
        record = {
            "source_id": relation.source_id,
            "target_id": relation.target_id,
            "relation_type": relation.relation_type,
            "status": relation.status,
            "basis_hash": relation.basis_hash,
            "relation_key": relation.relation_key,
        }
        if relation.source_id in published and relation.target_id in published:
            management[relation.relation_key] = record
        if (
            relation.relation_type in _rag_types()
            and relation.status == "source_reviewed"
            and relation.source_id in published
            and relation.target_id in published
        ):
            semantic[relation.relation_key] = record
    return semantic, management


def prepare_migration_actions(
    store: OfflineStore,
    documents: list[KnowledgeDocument],
    relations: list[DocumentRelation],
    records: list[LegacyDocumentRecord],
    manifest: ApprovedMigrationManifest,
    *,
    source_fingerprint: str,
    projection_fingerprint: str,
    reuse: list[VectorReuseAssessment],
    embedder: Embedder | None = None,
    live_session: object | None = None,
) -> dict[str, Any]:
    """Validate a manifest and build writes. Embeddings are resolved first."""
    if live_session is not None:
        raise MigrationApplyDisabled("live_migration_write_disabled")
    if manifest.source_fingerprint != source_fingerprint:
        raise MigrationApplyDisabled("source_drift")
    if manifest.projection_fingerprint != projection_fingerprint:
        raise MigrationApplyDisabled("projection_drift")
    if not manifest.selections and any(record.required_decisions for record in records):
        raise MigrationApplyDisabled("approved_manifest_required")

    by_document = {document.id: document for document in documents}
    selections = _selection_map(manifest)
    reuse_by_id = {item.document_id: item for item in reuse}
    prepared: list[dict[str, Any]] = []
    for record in records:
        document = by_document.get(record.document_id)
        if document is None:
            continue
        selection = selections.get(record.document_id)
        if not rag_publishable(record, selection):
            prepared.append({"id": document.id, "action": "withhold_search"})
            continue
        sanitized, _codes = sanitize_retrieval_body(document.body)
        production_hash = embedding_input_hash(document.title, sanitized)
        assessment = reuse_by_id.get(document.id)
        reusable = assessment is not None and assessment.disposition in {
            "possible_reuse",
            "definitive_reuse",
        }
        existing = store.chunks.get(_chunk_id(document.id))
        stored_hash = None if existing is None else existing.get("embedding_input_hash")
        if reusable and existing and existing.get("embedding") and stored_hash in (None, production_hash):
            embedding = list(existing["embedding"])
            reused = True
        else:
            if embedder is None:
                raise MigrationApplyDisabled("embedding_unavailable")
            embedding = list(embedder(document.id))
            reused = False
        attestation = None
        if selection and "attest_third_party_anonymization" in selection.accepted_decisions:
            attestation = "anonymized"
        prepared.append(
            {
                "id": document.id,
                "action": "publish_rag",
                "title": document.title,
                "text": sanitized,
                "embedding": embedding,
                "reused": reused,
                "type": document.type,
                "legacy_approval": record.legacy_approval,
                "third_party": attestation,
                "embedding_input_hash": production_hash,
                "body": document.body,
            }
        )
    published = {item["id"] for item in prepared if item["action"] == "publish_rag"}
    display_ids = [
        record.document_id
        for record in records
        if display_publishable(record, selections.get(record.document_id))
    ]
    semantic, management = _desired_relations(relations, published)
    return {
        "prepared": prepared,
        "published_ids": sorted(published),
        "display_ids": display_ids,
        "semantic": semantic,
        "management_relations": management,
    }


def execute_offline_migration(
    store: OfflineStore,
    documents: list[KnowledgeDocument],
    relations: list[DocumentRelation],
    records: list[LegacyDocumentRecord],
    manifest: ApprovedMigrationManifest,
    *,
    source_fingerprint: str,
    projection_fingerprint: str,
    reuse: list[VectorReuseAssessment],
    embedder: Embedder | None = None,
    live_session: object | None = None,
) -> dict[str, Any]:
    """Apply one approved manifest to ``store``.

    Embeddings are produced before the transaction starts. A failure rolls
    the store back to the pre-apply snapshot. Running the same manifest again
    updates the same keys.
    """
    actions = prepare_migration_actions(
        store,
        documents,
        relations,
        records,
        manifest,
        source_fingerprint=source_fingerprint,
        projection_fingerprint=projection_fingerprint,
        reuse=reuse,
        embedder=embedder,
        live_session=live_session,
    )
    store.begin()
    try:
        store._touch()
        store.schema = {"applied": True, "statements": list(management_schema_statements())}
        published: set[str] = set()
        for item in actions["prepared"]:
            if item["action"] != "publish_rag":
                _remove_search(store, item["id"])
                store.documents.pop(item["id"], None)
                store.display.pop(item["id"], None)
                continue
            published.add(item["id"])
            store._touch()
            store.notes[item["id"]] = {
                "id": item["id"],
                "type": item["type"],
                "title": item["title"],
                "text": item["text"],
                "embedding_input_hash": item["embedding_input_hash"],
            }
            _upsert_chunk(
                store,
                item["id"],
                item["text"],
                item["embedding"],
                reuse=item["reused"],
                embedding_input_hash=item["embedding_input_hash"],
            )
            store.documents[item["id"]] = {
                "id": item["id"],
                "type": item["type"],
                "body": item["body"],
                "legacy_approval": item["legacy_approval"],
                "admin_publication_approval": "reviewer_selected",
                "third_party": item["third_party"],
                "third_party_basis": "reviewer_selection" if item["third_party"] else None,
                "retrieval_text": item["text"],
            }
        for record in records:
            if record.document_id in actions["display_ids"]:
                store._touch()
                store.display[record.document_id] = {
                    "id": record.document_id,
                    "kind": "display_only",
                    "body": None,
                }
                store.notes.pop(record.document_id, None)
            elif record.document_id not in published:
                store.display.pop(record.document_id, None)
        store._touch()
        store.semantic = actions["semantic"]
        store.document_relations = actions["management_relations"]
        store.history.append("offline_migration_applied")
        store.commit()
    except Exception:
        store.rollback()
        raise
    return {
        "committed": True,
        "live_writes": 0,
        "note_ids": sorted(store.notes),
        "chunk_ids": sorted(store.chunks),
        "display_ids": sorted(store.display),
        "semantic_keys": sorted(store.semantic),
        "management_document_ids": sorted(store.documents),
        "management_relation_keys": sorted(store.document_relations),
    }


def _rag_types() -> set[str]:
    from app.ingestion.schema_allowlist import ALLOWED_RELATION_TYPES

    return set(ALLOWED_RELATION_TYPES)
