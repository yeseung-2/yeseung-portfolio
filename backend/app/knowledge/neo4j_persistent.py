"""Neo4j persistence for the management repository.

Each call loads the management graph, applies the existing source-store
operation, and commits that change in one transaction. The in-memory object
is the transaction workspace, not a fallback store. If the driver is missing,
calls fail instead of writing to process memory.

Source transfer writes KnowledgeDocument state only. Note and Chunk writes
happen on publish, or when an administrator links one existing note to its
source document. An unlinked legacy note is never replaced in operational mode.

Uniqueness comes from the database constraints. Updates take the node's write
lock before they compare ``storage_version``, so of two concurrent saves from
the same version one commits and the other gets ``version_conflict``.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Callable

from neo4j.exceptions import (
    ConstraintError,
    ServiceUnavailable,
    SessionExpired,
    TransientError,
)

from app.ingestion.schema_allowlist import ALLOWED_RELATION_TYPES
from app.knowledge.hashing import sha256_text
from app.knowledge.models import (
    DocumentRelation,
    DocumentRevision,
    KnowledgeDocument,
)
from app.knowledge.review_service import ReviewProgressEntry
from app.knowledge.sanitizer import retrieval_text, sanitize_retrieval_body
from app.knowledge.source_store import (
    MemorySourceRepository,
    PortfolioRecord,
    SourceStorageError,
    run_publish_batch,
    stand_in_embedder,
)
from app.knowledge.source_transfer import build_source_transfer_plan

_TYPE = re.compile(r"^[A-Z][A-Z0-9_]*$")
_driver: Any = None

_LOAD_DOCUMENTS = """
// source-load-documents
MATCH (d:KnowledgeDocument)
RETURN d.id AS id, d.storage_version AS storage_version, d.state_json AS state_json
ORDER BY d.id
"""

_LOAD_RELATIONS = """
// source-load-relations
MATCH (:KnowledgeDocument)-[r:DOCUMENT_RELATION]->(:KnowledgeDocument)
RETURN r.relation_key AS relation_key, r.layer AS layer, r.payload_json AS payload_json
"""

_LOAD_PROJECTS = """
// source-load-projects
MATCH (p:PortfolioProject)
RETURN p.id AS id, p.storage_version AS storage_version, p.payload_json AS payload_json
"""

_LOAD_EXCLUSIONS = """
// source-load-exclusions
MATCH (s:PortfolioSettings {id: 'source-transfer-exclusions'})
RETURN s.excluded_ids AS excluded_ids
"""

_LOAD_NOTES = """
// source-load-managed-notes
MATCH (n:Note)
WHERE n.managed_publication = true
OPTIONAL MATCH (n)-[:HAS_CHUNK]->(c:Chunk)
RETURN n.id AS id, n.title AS title, n.embedding_input_hash AS embedding_input_hash,
       c.id AS chunk_id, c.text AS text, c.embedding AS embedding,
       c.embedding_model AS embedding_model, c.embedding_revision AS embedding_revision,
       c.embedding_input_hash AS chunk_hash
"""

_LOAD_SEMANTIC = """
// source-load-managed-semantic
MATCH (a:Note)-[r]->(b:Note)
WHERE a.managed_publication = true AND b.managed_publication = true
  AND r.managed_publication = true AND type(r) <> 'HAS_CHUNK'
RETURN a.id AS source_id, b.id AS target_id, type(r) AS relation_type, r.relation_key AS relation_key
"""

_DOCUMENT_FIELDS = """
SET d.storage_version = coalesce($expected, 0) + 1,
    d.type = $type,
    d.title = $title,
    d.body = $body,
    d.content_hash = $content_hash,
    d.embedding_input_hash = $embedding_input_hash,
    d.metadata_hash = $metadata_hash,
    d.schema_version = $schema_version,
    d.visibility = $visibility,
    d.review_status = $review_status,
    d.retrieval_policy = $retrieval_policy,
    d.approval = $approval,
    d.disposition = $disposition,
    d.publication_applied = $publication_applied,
    d.legacy_approval = $legacy_approval,
    d.admin_publication_approval = $admin_publication_approval,
    d.state_json = $state_json
"""

# A concurrent create of the same id fails on the uniqueness constraint.
_CREATE_DOCUMENT = (
    """
// source-save-document
CREATE (d:KnowledgeDocument {id: $id})
"""
    + _DOCUMENT_FIELDS
    + "RETURN d.id AS id, d.storage_version AS storage_version"
)

# Writing ``_lock`` takes the node lock. The version is read after that.
_UPDATE_DOCUMENT = (
    """
// source-save-document
MATCH (d:KnowledgeDocument {id: $id})
SET d._lock = true
WITH d
WHERE d.storage_version = $expected
"""
    + _DOCUMENT_FIELDS
    + "REMOVE d._lock\nRETURN d.id AS id, d.storage_version AS storage_version"
)

_DELETE_RELATIONS = """
// source-delete-document-relations
MATCH (s:KnowledgeDocument)-[r:DOCUMENT_RELATION]->(t:KnowledgeDocument)
WHERE s.id = $id OR t.id = $id
DELETE r
"""

_SAVE_RELATION = """
// source-save-relation
MATCH (s:KnowledgeDocument {id: $source_id})
MATCH (t:KnowledgeDocument {id: $target_id})
MERGE (s)-[r:DOCUMENT_RELATION {relation_key: $relation_key}]->(t)
SET r.layer = $layer,
    r.relation_type = $relation_type,
    r.status = $status,
    r.basis = $basis,
    r.basis_hash = $basis_hash,
    r.payload_json = $payload_json
"""

_CREATE_PROJECT = """
// source-save-project
CREATE (p:PortfolioProject {id: $id})
SET p.storage_version = 1, p.payload_json = $payload_json
RETURN p.id AS id
"""

_UPDATE_PROJECT = """
// source-save-project
MATCH (p:PortfolioProject {id: $id})
SET p._lock = true
WITH p
WHERE p.storage_version = $expected
SET p.storage_version = $expected + 1, p.payload_json = $payload_json
REMOVE p._lock
RETURN p.id AS id
"""

_SAVE_EXCLUSIONS = """
// source-save-exclusions
MERGE (s:PortfolioSettings {id: 'source-transfer-exclusions'})
SET s.excluded_ids = $excluded_ids
"""

_NOTE_GUARD = """
// source-read-note-guard
MATCH (n:Note {id: $id})
RETURN n.managed_publication AS managed
"""

_LOAD_LEGACY_NOTE = """
// source-load-legacy-note
MATCH (n:Note {id: $id})
OPTIONAL MATCH (n)-[:HAS_CHUNK]->(c:Chunk)
RETURN n.id AS note_id,
       coalesce(n.managed_publication, false) AS managed,
       n.title AS title,
       c.id AS chunk_id,
       c.text AS text,
       c.embedding AS embedding,
       c.embedding_model AS embedding_model,
       c.embedding_revision AS embedding_revision,
       c.embedding_input_hash AS embedding_input_hash
"""

_LOAD_LEGACY_SEMANTIC = """
// source-load-legacy-semantic
MATCH (a:Note)-[r]->(b:Note)
WHERE a.id = $id OR b.id = $id
RETURN a.id AS source_id, b.id AS target_id, type(r) AS relation_type
"""

_LOAD_NOTE_IDS = """
// source-load-note-ids
MATCH (n:Note)
RETURN n.id AS id
"""

_ADOPT_NOTE = """
// source-adopt-managed-note
MATCH (n:Note {id: $id})
SET n.managed_publication = true,
    n.embedding_input_hash = $embedding_input_hash
"""

_ADOPT_CHUNK = """
// source-adopt-managed-chunk
MATCH (:Note {id: $id})-[:HAS_CHUNK]->(c:Chunk)
SET c.managed_publication = true,
    c.embedding_input_hash = $embedding_input_hash
"""

_MERGE_NOTE = """
// source-merge-managed-note
MERGE (n:Note {id: $id})
SET n.managed_publication = true,
    n.type = $type,
    n.title = $title,
    n.text = $text,
    n.source = $source,
    n.verification_scope = $verification_scope,
    n.visibility = $visibility,
    n.verified = $verified,
    n.embedding_model = $embedding_model,
    n.embedding_revision = $embedding_revision,
    n.embedding_input_hash = $embedding_input_hash
"""

_MERGE_CHUNK = """
// source-merge-managed-chunk
MERGE (c:Chunk {id: $chunk_id})
SET c.note_id = $id,
    c.text = $text,
    c.embedding = $embedding,
    c.embedding_model = $embedding_model,
    c.embedding_revision = $embedding_revision,
    c.embedding_input_hash = $embedding_input_hash,
    c.chunk_index = 0,
    c.managed_publication = true
WITH c
MATCH (n:Note {id: $id})
WHERE n.managed_publication = true
MERGE (n)-[:HAS_CHUNK]->(c)
"""

_DELETE_STALE_CHUNKS = """
// source-delete-stale-managed-chunks
MATCH (n:Note {id: $id})-[:HAS_CHUNK]->(c:Chunk)
WHERE n.managed_publication = true AND c.id <> $keep_id
DETACH DELETE c
"""

_REMOVE_NOTE = """
// source-remove-managed-search
MATCH (n:Note {id: $id})
WHERE n.managed_publication = true
OPTIONAL MATCH (n)-[h:HAS_CHUNK]->(c:Chunk)
DELETE h
WITH n, collect(c) AS chunks
FOREACH (chunk IN chunks | DETACH DELETE chunk)
WITH DISTINCT n
DETACH DELETE n
"""

_DELETE_SEMANTIC = """
// source-delete-managed-semantic
MATCH (a:Note)-[r]->(b:Note)
WHERE a.managed_publication = true AND b.managed_publication = true
  AND r.managed_publication = true AND type(r) <> 'HAS_CHUNK'
  AND (a.id = $id OR b.id = $id)
DELETE r
"""

_MARK_RECOVERY = """
// source-mark-recovery
MATCH (d:KnowledgeDocument {id: $id})
WHERE d.storage_version = $expected
SET d.recovery_status = $status
RETURN d.id AS id
"""


def bind_source_driver(driver: Any) -> None:
    global _driver
    _driver = driver


def overwrite_existing_notes() -> bool:
    """Global overwrite stays off in operational mode."""
    if os.environ.get("KNOWLEDGE_RUNTIME") == "operational":
        return False
    return os.environ.get("KNOWLEDGE_ALLOW_RETRIEVAL_OVERWRITE", "").lower() in {"1", "true", "yes"}


class UnavailableSource:
    """Connected mode without a driver. Methods fail and do not use memory."""

    persistence = "neo4j"
    available = False
    policy = None
    embedding_model = "BAAI/bge-m3"
    embedding_revision = "not-loaded"
    expected_dim = 1024
    weights_loaded = False

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)

        def _fail(*_args, **_kwargs):
            raise SourceStorageError("neo4j_unavailable")

        return _fail


def open_persistent_source():
    """Return the live store, or an unavailable store when the driver is absent.

    Pytest cannot reach the process driver unless a test opts into a double.
    That keeps the suite from writing to the operational database.
    """

    if os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("KNOWLEDGE_NEO4J_TEST_DOUBLE") != "1":
        return UnavailableSource()
    driver = _driver
    if driver is None or getattr(driver, "is_connected", True) is False:
        return UnavailableSource()
    store = Neo4jPersistentSource(driver)
    store.embedding_model = "BAAI/bge-m3"
    store.expected_dim = 1024
    policy_path = os.environ.get("KNOWLEDGE_POLICY_PATH")
    if policy_path:
        from app.knowledge.publication import load_strict_publication_policy

        store.policy = load_strict_publication_policy(policy_path)
    return store


def _dump(payload: object) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _load_json(value: Any, default: Any) -> Any:
    if value is None or value == "":
        return default
    if isinstance(value, (dict, list)):
        return value
    return json.loads(value)


def _rows(result: Any) -> list[Any]:
    if result is None:
        return []
    return list(result)


def _document_dump(document: KnowledgeDocument) -> dict[str, Any]:
    payload = document.model_dump()
    payload["source_path"] = ""
    return payload


def _doc_payload(mem: MemorySourceRepository, document_id: str) -> dict[str, Any]:
    document = mem.documents[document_id]
    published = mem.published.get(document_id)
    progress = mem.progress.get(document_id)
    return {
        "draft": _document_dump(document),
        "disposition": mem.dispositions.get(document_id),
        "history": list(mem.history.get(document_id, [])),
        "published": None if published is None else _document_dump(published),
        "revisions": [item.model_dump() for item in mem.revisions.get(document_id, [])],
        "snapshots": list(mem.revision_snapshots.get(document_id, [])),
        "progress": None if progress is None else progress.model_dump(),
    }


def _projection_payload(mem: MemorySourceRepository, document_id: str) -> dict[str, Any]:
    return {
        "note": mem.notes.get(document_id),
        "chunks": {
            key: value for key, value in mem.chunks.items() if value.get("note_id") == document_id
        },
        "semantic": {
            key: value
            for key, value in mem.semantic.items()
            if document_id in {value.get("source_id"), value.get("target_id")}
        },
    }


def _relation_token(mem: MemorySourceRepository) -> str:
    return _dump(
        {
            "draft": {key: value.model_dump() for key, value in sorted(mem.draft_relations.items())},
            "published": {
                key: value.model_dump() for key, value in sorted(mem.published_relations.items())
            },
        }
    )


def managed_semantic_query(relation_type: str) -> str:
    if relation_type not in ALLOWED_RELATION_TYPES or not _TYPE.match(relation_type):
        raise SourceStorageError("relation_type_not_rag")
    return (
        "// source-merge-managed-semantic\n"
        "MATCH (a:Note {id: $source_id})\n"
        "MATCH (b:Note {id: $target_id})\n"
        "WHERE a.managed_publication = true AND b.managed_publication = true\n"
        f"MERGE (a)-[r:{relation_type}]->(b)\n"
        "SET r.managed_publication = true, r.status = $status, "
        "r.basis_hash = $basis_hash, r.relation_key = $relation_key"
    )


class Neo4jPersistentSource:
    """Operational source store. Document identity comes from the graph, not a process counter."""

    persistence = "neo4j"
    available = True

    def __init__(self, driver: Any) -> None:
        self._driver = driver
        self.policy = None
        self.embedding_model = "BAAI/bge-m3"
        self.embedding_revision = "not-loaded"
        self.expected_dim = 1024
        self.weights_loaded = False
        self.fail_before_commit = False
        self.fail_verification = False
        self.fail_post_commit = False
        self.fail_persist = False
        self.before_write: Callable[[], None] | None = None

    def _open(self):
        opener = getattr(self._driver, "open_session", None)
        if opener is not None:
            return opener()
        return self._driver.session()

    def _blank(self) -> MemorySourceRepository:
        mem = MemorySourceRepository()
        mem.policy = self.policy
        mem.embedding_model = self.embedding_model
        mem.embedding_revision = self.embedding_revision
        mem.expected_dim = self.expected_dim
        mem.excluded_ids = []  # type: ignore[attr-defined]
        return mem

    def _hydrate(self, tx: Any) -> tuple[MemorySourceRepository, dict[str, Any]]:
        mem = self._blank()
        versions: dict[str, int] = {}
        for row in _rows(tx.run(_LOAD_DOCUMENTS)):
            state = _load_json(row["state_json"], None)
            if not isinstance(state, dict) or "draft" not in state:
                continue
            document = KnowledgeDocument.model_validate(state["draft"])
            mem.documents[document.id] = document
            versions[document.id] = int(row["storage_version"] or 0)
            mem.storage_versions[document.id] = versions[document.id]
            mem.dispositions[document.id] = state.get("disposition")
            mem.history[document.id] = list(state.get("history") or [])
            if state.get("published"):
                mem.published[document.id] = KnowledgeDocument.model_validate(state["published"])
            mem.revisions[document.id] = [
                DocumentRevision.model_validate(item) for item in state.get("revisions") or []
            ]
            mem.revision_snapshots[document.id] = list(state.get("snapshots") or [])
            if state.get("progress"):
                mem.progress[document.id] = ReviewProgressEntry.model_validate(state["progress"])
        for row in _rows(tx.run(_LOAD_RELATIONS)):
            payload = _load_json(row["payload_json"], None)
            if not isinstance(payload, dict):
                continue
            relation = DocumentRelation.model_validate(payload)
            if row["layer"] == "published":
                mem.published_relations[relation.relation_key] = relation
            else:
                mem.draft_relations[relation.relation_key] = relation
        project_versions: dict[str, int] = {}
        for row in _rows(tx.run(_LOAD_PROJECTS)):
            payload = _load_json(row["payload_json"], None)
            if not isinstance(payload, dict):
                continue
            record = PortfolioRecord.model_validate(payload)
            mem.projects[record.slug] = record
            project_versions[record.slug] = int(row["storage_version"] or 0)
        exclusion_rows = _rows(tx.run(_LOAD_EXCLUSIONS))
        excluded = []
        if exclusion_rows and exclusion_rows[0]["excluded_ids"]:
            excluded = [str(item) for item in exclusion_rows[0]["excluded_ids"]]
        mem.excluded_ids = excluded  # type: ignore[attr-defined]
        for row in _rows(tx.run(_LOAD_NOTES)):
            mem.notes[row["id"]] = {
                "id": row["id"],
                "title": row["title"],
                "embedding_input_hash": row["embedding_input_hash"],
            }
            if row["chunk_id"]:
                mem.chunks[row["chunk_id"]] = {
                    "id": row["chunk_id"],
                    "note_id": row["id"],
                    "text": row["text"],
                    "embedding": list(row["embedding"] or []),
                    "embedding_model": row["embedding_model"],
                    "embedding_revision": row["embedding_revision"],
                    "embedding_input_hash": row["chunk_hash"],
                }
        for row in _rows(tx.run(_LOAD_SEMANTIC)):
            key = row["relation_key"] or f"{row['source_id']}|{row['relation_type']}|{row['target_id']}"
            mem.semantic[key] = {
                "source_id": row["source_id"],
                "target_id": row["target_id"],
                "relation_type": row["relation_type"],
            }
        snapshot = {
            "versions": versions,
            "project_versions": project_versions,
            "documents": {document_id: _dump(_doc_payload(mem, document_id)) for document_id in mem.documents},
            "relations": _relation_token(mem),
            "projects": {slug: record.model_dump() for slug, record in mem.projects.items()},
            "notes": {
                document_id: _dump(_projection_payload(mem, document_id))
                for document_id in set(mem.notes) | set(mem.documents)
            },
            "excluded": list(excluded),
        }
        return mem, snapshot

    def _session_call(self, fn: Callable[[Any], Any]) -> Any:
        with self._open() as session:
            try:
                tx = session.begin_transaction()
            except (ServiceUnavailable, SessionExpired) as exc:
                raise SourceStorageError("neo4j_unavailable") from exc
            try:
                result = fn(tx)
                tx.commit()
                return result
            except Exception as exc:
                try:
                    tx.rollback()
                except Exception:
                    pass
                if isinstance(exc, (ConstraintError, TransientError)):
                    raise SourceStorageError("version_conflict") from exc
                if isinstance(exc, (ServiceUnavailable, SessionExpired)):
                    raise SourceStorageError("neo4j_unavailable") from exc
                raise
            finally:
                try:
                    tx.close()
                except Exception:
                    pass

    def _read(self, fn: Callable[[MemorySourceRepository], Any]) -> Any:
        def work(tx):
            mem, _snapshot = self._hydrate(tx)
            return fn(mem)

        holder: dict[str, Any] = {}

        def run(tx):
            holder["value"] = work(tx)
            raise _ReadComplete

        try:
            self._session_call(run)
        except _ReadComplete:
            return holder["value"]
        return holder.get("value")

    def _write(self, fn: Callable[[MemorySourceRepository], Any], *, retrieval: bool) -> Any:
        holder: dict[str, Any] = {}

        def run(tx):
            mem, snapshot = self._hydrate(tx)
            holder["value"] = fn(mem)
            if self.before_write is not None:
                hook = self.before_write
                self.before_write = None
                hook()
            self._persist(tx, mem, snapshot, retrieval=retrieval)
            if self.fail_persist:
                raise SourceStorageError("injected_write_failure")

        self._session_call(run)
        return holder.get("value")

    def _persist(self, tx: Any, mem: MemorySourceRepository, snapshot: dict[str, Any], *, retrieval: bool) -> None:
        dirty = self._dirty_documents(mem, snapshot)
        relation_changed = _relation_token(mem) != snapshot["relations"]
        if relation_changed:
            dirty |= self._changed_relation_endpoints(mem, snapshot)
        for document_id in sorted(dirty):
            if document_id not in mem.documents:
                continue
            self._save_document(tx, mem, document_id, snapshot["versions"].get(document_id))
        if relation_changed:
            for document_id in sorted(dirty):
                tx.run(_DELETE_RELATIONS, {"id": document_id})
            self._save_relations(tx, mem, dirty)
        for slug, record in mem.projects.items():
            payload = record.model_dump()
            if payload == snapshot["projects"].get(slug):
                continue
            rows = _rows(
                tx.run(
                    _UPDATE_PROJECT if slug in snapshot["project_versions"] else _CREATE_PROJECT,
                    {
                        "id": slug,
                        "expected": snapshot["project_versions"].get(slug),
                        "payload_json": _dump(payload),
                    },
                )
            )
            if not rows:
                raise SourceStorageError("version_conflict")
        excluded = list(getattr(mem, "excluded_ids", []))
        if excluded != snapshot["excluded"]:
            tx.run(_SAVE_EXCLUSIONS, {"excluded_ids": excluded})
        note_ids = set(mem.notes) | set(snapshot["notes"]) | set(mem.documents)
        projection_changed = False
        changed_notes: set[str] = set()
        for document_id in note_ids:
            token = _dump(_projection_payload(mem, document_id))
            if token != snapshot["notes"].get(document_id, _dump(_projection_payload(self._blank(), document_id))):
                projection_changed = True
                changed_notes.add(document_id)
        if projection_changed and not retrieval:
            raise SourceStorageError("retrieval_write_blocked")
        if projection_changed and retrieval:
            for document_id in sorted(changed_notes):
                self._save_projection(tx, mem, document_id)
        link = getattr(mem, "pending_link", None)
        if isinstance(link, dict):
            self._apply_retrieval_link(tx, link)
            mem.pending_link = None

    def _changed_relation_endpoints(self, mem: MemorySourceRepository, snapshot: dict[str, Any]) -> set[str]:
        """Endpoints of added, removed, or edited relations only."""
        before = json.loads(snapshot["relations"])
        after = json.loads(_relation_token(mem))
        endpoints: set[str] = set()
        for layer in ("draft", "published"):
            for key in before[layer].keys() | after[layer].keys():
                old, new = before[layer].get(key), after[layer].get(key)
                if old != new:
                    for item in (old, new):
                        if item is not None:
                            endpoints |= {item["source_id"], item["target_id"]}
        return endpoints

    def _dirty_documents(self, mem: MemorySourceRepository, snapshot: dict[str, Any]) -> set[str]:
        dirty: set[str] = set()
        for document_id in mem.documents:
            if _dump(_doc_payload(mem, document_id)) != snapshot["documents"].get(document_id):
                dirty.add(document_id)
        for document_id in snapshot["documents"]:
            if document_id not in mem.documents:
                dirty.add(document_id)
        return dirty

    def _save_document(self, tx: Any, mem: MemorySourceRepository, document_id: str, expected: int | None) -> None:
        document = mem.documents[document_id]
        published = document_id in mem.published
        try:
            rows = _rows(
                tx.run(
                    _CREATE_DOCUMENT if expected is None else _UPDATE_DOCUMENT,
                    {
                        "id": document.id,
                        "expected": expected,
                        "type": document.type,
                        "title": document.title,
                        "body": document.body,
                        "content_hash": document.content_hash,
                        "embedding_input_hash": document.embedding_input_hash,
                        "metadata_hash": document.metadata_hash,
                        "schema_version": document.schema_version,
                        "visibility": document.visibility,
                        "review_status": document.review_status,
                        "retrieval_policy": document.retrieval_policy,
                        "approval": document.approval,
                        "disposition": mem.dispositions.get(document_id),
                        "publication_applied": published,
                        "legacy_approval": document.approval,
                        "admin_publication_approval": document.approval if published else None,
                        "state_json": _dump(_doc_payload(mem, document_id)),
                    },
                )
            )
        except ConstraintError as exc:
            raise SourceStorageError("document_id_taken") from exc
        if not rows:
            raise SourceStorageError("version_conflict" if expected is not None else "document_id_taken")

    def _save_relations(self, tx: Any, mem: MemorySourceRepository, dirty: set[str]) -> None:
        layers = (("draft", mem.draft_relations), ("published", mem.published_relations))
        for layer, relations in layers:
            for relation in relations.values():
                if relation.source_id not in dirty and relation.target_id not in dirty:
                    continue
                if relation.source_id not in mem.documents or relation.target_id not in mem.documents:
                    raise SourceStorageError("missing_relation_target")
                tx.run(
                    _SAVE_RELATION,
                    {
                        "source_id": relation.source_id,
                        "target_id": relation.target_id,
                        "relation_key": f"{layer}:{relation.relation_key}",
                        "layer": layer,
                        "relation_type": relation.relation_type,
                        "status": relation.status,
                        "basis": relation.basis,
                        "basis_hash": relation.basis_hash,
                        "payload_json": _dump(relation.model_dump()),
                    },
                )

    def _save_projection(self, tx: Any, mem: MemorySourceRepository, document_id: str) -> None:
        note = mem.notes.get(document_id)
        if note is None:
            tx.run(_REMOVE_NOTE, {"id": document_id})
            tx.run(_DELETE_SEMANTIC, {"id": document_id})
            return
        # The takeover is part of this publish transaction. It is compared again
        # here, so a note that changed since validation is not replaced.
        problems = self._takeover_problems(tx, mem, document_id)
        if problems:
            raise SourceStorageError("existing_retrieval_note_protected", problems[1:])
        document = mem.published.get(document_id) or mem.documents[document_id]
        chunk = None
        for item in mem.chunks.values():
            if item.get("note_id") == document_id:
                chunk = item
                break
        tx.run(
            _MERGE_NOTE,
            {
                "id": document_id,
                "type": document.type,
                "title": note.get("title") or document.title,
                "text": sanitize_retrieval_body(document.body)[0],
                "source": list(document.source),
                "verification_scope": document.verification_scope,
                "visibility": document.visibility,
                "verified": document.verified is True,
                "embedding_model": None if chunk is None else chunk.get("embedding_model"),
                "embedding_revision": None if chunk is None else chunk.get("embedding_revision"),
                "embedding_input_hash": note.get("embedding_input_hash"),
            },
        )
        keep_id = "" if chunk is None else str(chunk.get("id") or "")
        if chunk is not None:
            tx.run(
                _MERGE_CHUNK,
                {
                    "id": document_id,
                    "chunk_id": keep_id,
                    "text": chunk.get("text"),
                    "embedding": list(chunk.get("embedding") or []),
                    "embedding_model": chunk.get("embedding_model"),
                    "embedding_revision": chunk.get("embedding_revision"),
                    "embedding_input_hash": chunk.get("embedding_input_hash"),
                },
            )
        tx.run(_DELETE_STALE_CHUNKS, {"id": document_id, "keep_id": keep_id})
        tx.run(_DELETE_SEMANTIC, {"id": document_id})
        for key, item in mem.semantic.items():
            if document_id not in {item.get("source_id"), item.get("target_id")}:
                continue
            relation_type = str(item.get("relation_type") or "")
            published = mem.published_relations.get(key)
            tx.run(
                managed_semantic_query(relation_type),
                {
                    "source_id": item.get("source_id"),
                    "target_id": item.get("target_id"),
                    "status": None if published is None else published.status,
                    "basis_hash": "" if published is None else published.basis_hash,
                    "relation_key": key,
                },
            )

    def _verify_publication(self, document_id: str, model: str, revision: str) -> None:
        if self.fail_post_commit:
            mem = self._read(lambda item: item)
            self._mark_recovery(document_id, mem.storage_versions.get(document_id, 0))
            raise SourceStorageError("publish_committed_verification_failed")
        mem = self._read(lambda item: item)
        document = mem.published.get(document_id)
        rag = document_id in mem.notes
        if document is None or not mem._verify(document, rag, model, revision):
            self._mark_recovery(document_id, mem.storage_versions.get(document_id, 0))
            raise SourceStorageError("publish_committed_verification_failed")

    def _mark_recovery(self, document_id: str, version: int) -> None:
        found: list[Any] = []

        def run(tx):
            found.extend(
                _rows(
                    tx.run(
                        _MARK_RECOVERY,
                        {"id": document_id, "expected": version, "status": "verification_failed"},
                    )
                )
            )

        self._session_call(run)
        if not found:
            raise SourceStorageError("recovery_version_conflict")

    def list_documents(self, *, query: str = "", document_type: str | None = None) -> list[dict[str, Any]]:
        return self._read(lambda mem: mem.list_documents(query=query, document_type=document_type))

    def get_document(self, document_id: str) -> dict[str, Any]:
        return self._read(lambda mem: mem.get_document(document_id))

    def create_document(self, fields: dict[str, Any], *, sensitive_storage_approved: bool = False) -> dict[str, Any]:
        return self._write(
            lambda mem: mem.create_document(fields, sensitive_storage_approved=sensitive_storage_approved),
            retrieval=False,
        )

    def save_draft(
        self,
        document_id: str,
        fields: dict[str, Any],
        *,
        sensitive_storage_approved: bool = False,
    ) -> dict[str, Any]:
        return self._write(
            lambda mem: mem.save_draft(
                document_id,
                fields,
                sensitive_storage_approved=sensitive_storage_approved,
            ),
            retrieval=False,
        )

    def save_review(self, document_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        return self._write(lambda mem: mem.save_review(document_id, fields), retrieval=False)

    def review_rows(self) -> list[dict[str, Any]]:
        return self._read(lambda mem: mem.review_rows())

    def restore_profile(self, fields: dict[str, Any], relations: list[DocumentRelation]) -> dict[str, Any]:
        return self._write(lambda mem: mem.restore_profile(fields, relations), retrieval=False)

    def publish_batch(self, document_ids: list[str], *, embed_many, **options: Any) -> list[dict[str, Any]]:
        return run_publish_batch(self, self._read(lambda mem: mem), document_ids, embed_many, options)

    def add_relation(self, document_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        return self._write(lambda mem: mem.add_relation(document_id, fields), retrieval=False)

    def delete_relation(self, document_id: str, relation_key: str) -> None:
        self._write(lambda mem: mem.delete_relation(document_id, relation_key), retrieval=False)

    def list_relations(self) -> list[dict[str, Any]]:
        return self._read(lambda mem: mem.list_relations())

    def history_for(self, document_id: str) -> list[dict[str, Any]]:
        return self._read(lambda mem: mem.history_for(document_id))

    def revisions_for(self, document_id: str) -> list[dict[str, Any]]:
        return self._read(lambda mem: mem.revisions_for(document_id))

    def validate_publication(self, document_id: str) -> dict[str, Any]:
        def work(tx: Any) -> dict[str, Any]:
            mem, _snapshot = self._hydrate(tx)
            result = mem.validate_publication(document_id)
            if result.get("rag_accepted") and self._legacy_note_blocks(tx, document_id):
                problems = self._link_problems(tx, mem, document_id)
                result = {
                    **result,
                    "ok": result["ok"] and not problems,
                    "errors": [*result["errors"], *problems],
                    "links_existing_note": not problems,
                }
            return result

        return self._read_tx(work)

    def _takeover_problems(self, tx: Any, mem: MemorySourceRepository, document_id: str) -> list[str]:
        return self._link_problems(tx, mem, document_id) if self._legacy_note_blocks(tx, document_id) else []

    def _link_problems(self, tx: Any, mem: MemorySourceRepository, document_id: str) -> list[str]:
        """Reasons the legacy note may not be taken over. Empty when it may."""
        from app.knowledge.retrieval_link import INFORMATIONAL_REASONS

        assessment = self._assess(self._link_state(tx, mem, document_id))
        if assessment["ok"]:
            return []
        return ["existing_retrieval_note_protected"] + [
            reason for reason in assessment["reasons"] if reason not in INFORMATIONAL_REASONS
        ]

    def _legacy_note_blocks(self, tx: Any, document_id: str) -> bool:
        rows = _rows(tx.run(_NOTE_GUARD, {"id": document_id}))
        return bool(rows) and rows[0]["managed"] is not True and not overwrite_existing_notes()

    def publish(
        self,
        document_id: str,
        *,
        embedder,
        embedding_model: str | None = None,
        embedding_revision: str | None = None,
        expected_dim: int | None = None,
        weights_loaded: bool = False,
    ) -> dict[str, Any]:
        if embedder is stand_in_embedder:
            raise SourceStorageError("stand_in_embedding_blocked")
        model = embedding_model or self.embedding_model
        revision = embedding_revision or self.embedding_revision
        dimension = self.expected_dim if expected_dim is None else expected_dim
        preview = self._read(lambda mem: mem)
        version = preview.storage_versions.get(document_id, 0)
        takes_over = self._read_tx(lambda tx: self._legacy_note_blocks(tx, document_id))
        text = preview.embed_text_for_publish(
            document_id,
            embedding_model=model,
            embedding_revision=revision,
        )
        vector = None
        if text is not None:
            problems = self._read_tx(lambda tx: self._takeover_problems(tx, self._hydrate(tx)[0], document_id))
            if problems:
                raise SourceStorageError("existing_retrieval_note_protected", problems[1:])
            vector = list(embedder(text))
            if len(vector) != dimension:
                raise SourceStorageError("embedding_dimension_mismatch")

        def apply(mem: MemorySourceRepository) -> dict[str, Any]:
            if mem.storage_versions.get(document_id, 0) != version:
                raise SourceStorageError("version_conflict")
            mem.fail_before_commit = self.fail_before_commit
            mem.fail_verification = self.fail_verification
            cached = (
                (lambda _text: vector)
                if text is not None
                else (lambda _text: (_ for _ in ()).throw(SourceStorageError("unexpected_embed")))
            )
            outcome = mem.publish(
                document_id,
                embedder=cached,
                embedding_model=model,
                embedding_revision=revision,
                expected_dim=dimension,
                weights_loaded=weights_loaded or text is not None,
            )
            if takes_over and document_id in mem.notes:
                mem.history[document_id][-1]["linked_existing_note"] = True
            return outcome

        result = self._write(apply, retrieval=True)
        self._verify_publication(document_id, model, revision)
        return result

    def assess_existing_retrieval(self, document_id: str) -> dict[str, Any]:
        """Compare one document with its existing note. Reads only."""
        loaded = self._load_link_state(document_id)
        if loaded is None:
            raise KeyError(document_id)
        return self._assess(loaded)

    @staticmethod
    def _assess(loaded: dict[str, Any]) -> dict[str, Any]:
        from app.knowledge.retrieval_link import assess_retrieval_link

        keys = (
            "document", "disposition", "policy", "snapshots", "note_present", "chunks",
            "legacy_relations", "draft_relations", "source_ids", "note_ids", "managed",
        )
        result = assess_retrieval_link(**{key: loaded[key] for key in keys})
        return {"document_id": loaded["document"].id, "published": loaded["published"], **result}

    def link_existing_retrieval(
        self,
        document_id: str,
        *,
        confirm_checks: list[str],
        embedder=None,
    ) -> dict[str, Any]:
        """Transfer one legacy note to the management layer.

        Needs an approved document and every named check. Does not publish the
        document and does not use the global overwrite flag. The transferred
        note stays out of operational search until a separate publish.
        """

        from app.embedding import MODEL_ID
        from app.knowledge.operational_embedding import EXPECTED_REVISION, require_bge_m3_embedder
        from app.knowledge.retrieval_link import REQUIRED_LINK_CHECKS

        loaded = self._load_link_state(document_id)
        if loaded is None:
            raise KeyError(document_id)
        if loaded["managed"]:
            return self._link_result(already_managed=True, embedded=False, published=loaded["published"], reasons=[])
        if set(confirm_checks) != REQUIRED_LINK_CHECKS:
            raise SourceStorageError("link_verification_failed", ["confirm_checks_incomplete"])
        assessment = self._assess(loaded)
        reasons = list(assessment["reasons"])
        if not assessment["ok"]:
            raise SourceStorageError("link_verification_failed", reasons + list(assessment["approval_errors"]))
        document = loaded["document"]
        reuse = bool(assessment["reuse_embedding"])
        vector = None
        if not reuse:
            if embedder is None:
                embedder, _revision = require_bge_m3_embedder()
            vector = list(embedder(retrieval_text(document.title, document.body)))
            if len(vector) != self.expected_dim:
                raise SourceStorageError("embedding_dimension_mismatch")
        payload = {
            "id": document_id,
            "reuse": reuse,
            "before": loaded["chunks"],
            "vector": vector,
            "document": document,
            "embedding_input_hash": assessment["embedding_input_hash"],
            "revision": EXPECTED_REVISION,
            "model": MODEL_ID,
        }
        version = loaded["storage_version"]

        def mutate(mem: MemorySourceRepository) -> None:
            if mem.storage_versions.get(document_id) != version:
                raise SourceStorageError("version_conflict")
            mem._remember(document, "link_existing_retrieval")
            mem.history[document_id][-1].update(
                {
                    "checks": sorted(REQUIRED_LINK_CHECKS),
                    "approval": document.approval,
                    "reuse_embedding": reuse,
                    "embedding_revision": EXPECTED_REVISION,
                    "published": False,
                }
            )
            mem.pending_link = payload  # type: ignore[attr-defined]

        self._write(mutate, retrieval=False)
        after = self._load_link_state(document_id)
        if after is None or not after["managed"] or after["published"] != loaded["published"]:
            raise SourceStorageError("link_verification_failed", ["post_check_failed"])
        stored = after["chunks"][0] if len(after["chunks"]) == 1 else {}
        wanted = loaded["chunks"][0]["embedding"] if reuse else vector
        if (
            stored.get("embedding") != wanted
            or stored.get("embedding_revision") != EXPECTED_REVISION
            or stored.get("embedding_input_hash") != assessment["embedding_input_hash"]
        ):
            raise SourceStorageError("link_verification_failed", ["post_check_failed"])
        return self._link_result(
            already_managed=False, embedded=not reuse, published=loaded["published"], reasons=reasons
        )

    @staticmethod
    def _link_result(*, already_managed: bool, embedded: bool, published: bool, reasons: list[str]) -> dict[str, Any]:
        return {
            "ok": True,
            "linked": True,
            "already_managed": already_managed,
            "embedded": embedded,
            "published": published,
            "reasons": reasons,
        }

    def _load_link_state(self, document_id: str) -> dict[str, Any] | None:
        def work(tx: Any) -> dict[str, Any] | None:
            mem, _snapshot = self._hydrate(tx)
            return self._link_state(tx, mem, document_id)

        return self._read_tx(work)

    def _link_state(self, tx: Any, mem: MemorySourceRepository, document_id: str) -> dict[str, Any] | None:
        document = mem.documents.get(document_id)
        if document is None:
            return None
        rows = _rows(tx.run(_LOAD_LEGACY_NOTE, {"id": document_id}))
        relations = [
            (row["source_id"], row["relation_type"], row["target_id"])
            for row in _rows(tx.run(_LOAD_LEGACY_SEMANTIC, {"id": document_id}))
        ]
        chunks = []
        managed = False
        note_present = bool(rows)
        for row in rows:
            managed = row["managed"] is True
            if row["chunk_id"]:
                chunks.append(self._link_chunk(row))
        return {
            "document": document,
            "disposition": mem.dispositions.get(document_id),
            "policy": mem.policy,
            "snapshots": mem.revisions_for(document_id),
            "storage_version": mem.storage_versions.get(document_id),
            "published": document_id in mem.published,
            "note_present": note_present,
            "managed": managed,
            "chunks": chunks,
            "legacy_relations": relations,
            "draft_relations": list(mem.draft_relations.values()),
            "source_ids": set(mem.documents),
            # Publishing a neighbour already compared and rewrote its edges, so
            # only notes that are still legacy are compared here.
            "note_ids": {row["id"] for row in _rows(tx.run(_LOAD_NOTE_IDS))}
            - (set(mem.published) - {document_id}),
        }

    def _read_tx(self, work: Callable[[Any], Any]) -> Any:
        holder: dict[str, Any] = {}

        def run(tx: Any) -> None:
            holder["value"] = work(tx)
            raise _ReadComplete

        try:
            self._session_call(run)
        except _ReadComplete:
            return holder.get("value")
        return holder.get("value")

    @staticmethod
    def _link_chunk(row: Any) -> dict[str, Any]:
        return {
            "note_id": row["note_id"],
            "chunk_id": row["chunk_id"],
            "text": row["text"],
            "embedding": list(row["embedding"] or []),
            "embedding_model": row["embedding_model"],
            "embedding_revision": row["embedding_revision"],
            "embedding_input_hash": row["embedding_input_hash"],
        }

    def _apply_retrieval_link(self, tx: Any, link: dict[str, Any]) -> None:
        """Write the one approved note. Aborts if it changed since the comparison."""
        rows = _rows(tx.run(_LOAD_LEGACY_NOTE, {"id": link["id"]}))
        current = [self._link_chunk(row) for row in rows if row["chunk_id"]]
        if current != link["before"] or any(row["managed"] is True for row in rows):
            raise SourceStorageError("link_verification_failed", ["retrieval_changed"])
        if link["reuse"]:
            params = {"id": link["id"], "embedding_input_hash": link["embedding_input_hash"]}
            tx.run(_ADOPT_NOTE, params)
            tx.run(_ADOPT_CHUNK, params)
            return
        document: KnowledgeDocument = link["document"]
        embedding = {
            "embedding_model": link["model"],
            "embedding_revision": link["revision"],
            "embedding_input_hash": link["embedding_input_hash"],
        }
        tx.run(
            _MERGE_NOTE,
            {
                "id": link["id"],
                "type": document.type,
                "title": document.title,
                "text": sanitize_retrieval_body(document.body)[0],
                "source": list(document.source),
                "verification_scope": document.verification_scope,
                "visibility": document.visibility,
                "verified": document.verified is True,
                **embedding,
            },
        )
        tx.run(
            _MERGE_CHUNK,
            {
                "id": link["id"],
                "chunk_id": link["before"][0]["chunk_id"],
                "text": retrieval_text(document.title, document.body),
                "embedding": list(link["vector"]),
                **embedding,
            },
        )

    def unpublish(self, document_id: str) -> dict[str, Any]:
        return self._write(lambda mem: mem.unpublish(document_id), retrieval=True)

    def transfer_inputs(self) -> tuple[list[KnowledgeDocument], list[DocumentRelation]]:
        return self._read(lambda mem: mem.transfer_inputs())

    def save_project(self, fields: dict[str, Any]) -> PortfolioRecord:
        return self._write(lambda mem: mem.save_project(fields), retrieval=False)

    def list_projects(self) -> list[PortfolioRecord]:
        return self._read(lambda mem: mem.list_projects())

    def published_documents(self) -> list[KnowledgeDocument]:
        return self._read(lambda mem: mem.published_documents())

    def published_relation_list(self) -> list[DocumentRelation]:
        return self._read(lambda mem: mem.published_relation_list())

    def published_progress(self) -> dict[str, ReviewProgressEntry]:
        return self._read(lambda mem: mem.published_progress())

    def published_chunk_ids_containing(self, query: str) -> list[str]:
        return self._read(lambda mem: mem.published_chunk_ids_containing(query))

    def public_display_payload(self) -> dict[str, Any] | None:
        return self._read(lambda mem: mem.public_display_payload())


class _ReadComplete(Exception):
    """Stops a read transaction before commit."""


def _fingerprint(mem: MemorySourceRepository, document_ids: set[str]) -> str:
    rows = [
        {"id": document_id, "content_hash": mem.documents[document_id].content_hash}
        for document_id in sorted(document_ids)
        if document_id in mem.documents
    ]
    return sha256_text("source-transfer-v1\n" + _dump(rows))


def apply_confirmed_source_transfer(
    driver: Any,
    documents: list[KnowledgeDocument],
    relations: list[DocumentRelation],
    progress: dict[str, ReviewProgressEntry] | None = None,
    *,
    confirm: bool = False,
) -> dict[str, Any]:
    """Insert missing source documents. Does not publish, embed, or modify Note nodes.

    ``confirm`` must be true. A second run inserts nothing when the ids already
    exist. Excluded ids are recorded without their bodies.
    """

    if confirm is not True:
        raise SourceStorageError("source_transfer_not_confirmed")
    plan = build_source_transfer_plan(documents, relations, progress)
    stored_ids = {
        item.document_id
        for item in plan.documents
        if item.storage in {"store", "store_without_publication"}
    }
    excluded_ids = sorted(
        item.document_id for item in plan.documents if item.storage == "exclude"
    )
    by_id = {document.id: document for document in documents}
    included = [item for item in plan.relations if item.included]
    relation_by_key = {relation.relation_key: relation for relation in relations}
    store = Neo4jPersistentSource(driver)
    inserted: list[str] = []
    linked: list[str] = []

    def mutate(mem: MemorySourceRepository) -> None:
        for document_id in sorted(stored_ids):
            if document_id in mem.documents:
                continue
            source = by_id[document_id].model_copy(update={"source_path": ""})
            mem.documents[document_id] = source
            entry = None if progress is None else progress.get(document_id)
            mem.dispositions[document_id] = None if entry is None else entry.disposition
            revision = DocumentRevision(
                document_id=document_id,
                revision=1,
                content_hash=source.content_hash,
                embedding_input_hash=source.embedding_input_hash,
                schema_version=source.schema_version,
                published=False,
            )
            mem.revisions[document_id] = [revision]
            mem.revision_snapshots[document_id] = [
                {
                    "revision": 1,
                    "title": source.title,
                    "body": source.body,
                    "content_hash": source.content_hash,
                    "embedding_input_hash": source.embedding_input_hash,
                    "published": False,
                }
            ]
            mem.history.setdefault(document_id, []).append(
                {"action": "source_transfer", "content_hash": source.content_hash, "revision": None}
            )
            inserted.append(document_id)
        for item in included:
            relation = relation_by_key.get(item.relation_key)
            if relation is None or relation.relation_key in mem.draft_relations:
                continue
            if relation.source_id not in mem.documents or relation.target_id not in mem.documents:
                continue
            mem.draft_relations[relation.relation_key] = relation
            linked.append(relation.relation_key)
        current = set(getattr(mem, "excluded_ids", []))
        mem.excluded_ids = sorted(current | set(excluded_ids))  # type: ignore[attr-defined]

    before = store._read(lambda mem: _fingerprint(mem, stored_ids))
    store._write(mutate, retrieval=False)
    after_mem = store._read(lambda mem: mem)
    missing = sorted(document_id for document_id in stored_ids if document_id not in after_mem.documents)
    if missing:
        raise SourceStorageError("source_transfer_verification_failed")
    leaked = [
        document_id
        for document_id in excluded_ids
        if document_id in after_mem.documents and document_id not in stored_ids
    ]
    if leaked:
        raise SourceStorageError("source_transfer_verification_failed")
    published = [document_id for document_id in inserted if document_id in after_mem.published]
    if published:
        raise SourceStorageError("source_transfer_published")
    return {
        "writes_executed": len(inserted) + len(linked),
        "stored_ids": sorted(stored_ids),
        "excluded_ids": excluded_ids,
        "inserted_ids": sorted(inserted),
        "fingerprint_before": before,
        "fingerprint_after": _fingerprint(after_mem, stored_ids),
        "publication_applied": 0,
        "retrieval_modified": False,
    }
