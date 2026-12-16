"""In-process source repository for the management layer.

Drafts stay separate from the last published revision. Saving a draft does
not embed and does not change the public projection. Live Neo4j writes are
not performed here. The default embedder does not load BGE-M3 weights.
"""

from __future__ import annotations

import os
import re
import threading
from datetime import datetime, timezone
from typing import Any

from app.ingestion.schema_allowlist import ALLOWED_NOTE_TYPES
from app.knowledge.legacy import candidate_publication_categories
from app.knowledge.models import (
    DocumentRelation,
    DocumentRevision,
    KnowledgeDocument,
    build_knowledge_document,
)
from app.knowledge.review_service import ReviewProgressEntry
from app.knowledge.source_common import (  # noqa: F401 - public names re-exported from here
    BATCH_EXCLUDED_IDS,
    CACHE_LIMIT,
    _CLIENT_ID,
    _ID_PREFIX,
    Embedder,
    PortfolioRecord,
    PublishConflict,
    SourceStorageError,
    run_publish_batch,
    stand_in_embedder,
)
from app.knowledge.source_public import PublicReadMixin
from app.knowledge.source_publication import PublicationMixin
from app.knowledge.source_relations import RelationsMixin
from app.knowledge.source_transfer import classify_storage


class MemorySourceRepository(PublicationMixin, RelationsMixin, PublicReadMixin):
    def __init__(self) -> None:
        self.documents: dict[str, KnowledgeDocument] = {}
        self.dispositions: dict[str, str | None] = {}
        self.draft_relations: dict[str, DocumentRelation] = {}
        self.published: dict[str, KnowledgeDocument] = {}
        self.published_relations: dict[str, DocumentRelation] = {}
        self.revisions: dict[str, list[DocumentRevision]] = {}
        self.revision_snapshots: dict[str, list[dict[str, Any]]] = {}
        self.history: dict[str, list[dict[str, Any]]] = {}
        self.progress: dict[str, ReviewProgressEntry] = {}
        self.notes: dict[str, dict[str, Any]] = {}
        self.chunks: dict[str, dict[str, Any]] = {}
        self.semantic: dict[str, dict[str, Any]] = {}
        self.projects: dict[str, PortfolioRecord] = {}
        self.policy: dict[str, Any] | None = None
        self.embed_calls: list[str] = []
        self.embedding_model = "stand-in"
        self.embedding_revision = "not-loaded"
        self.expected_dim = 8
        self.weights_loaded = False
        self.fail_before_commit = False
        self.fail_verification = False
        self.storage_versions: dict[str, int] = {}
        self.persistence = "memory"
        self.available = True
        self._publishing: set[str] = set()
        self._lock = threading.RLock()

    def list_documents(self, *, query: str = "", document_type: str | None = None) -> list[dict[str, Any]]:
        needle = query.strip().casefold()
        rows = []
        for document in self.documents.values():
            if document_type and document.type != document_type:
                continue
            if needle and needle not in document.id.casefold() and needle not in document.title.casefold():
                continue
            published = self.published.get(document.id)
            rows.append(
                {
                    "id": document.id,
                    "type": document.type,
                    "title": document.title,
                    "review_status": document.review_status,
                    "disposition": self.dispositions.get(document.id),
                    "retrieval_policy": document.retrieval_policy,
                    "published": published is not None,
                    "published_revision": self._revision_number(document.id),
                }
            )
        rows.sort(key=lambda item: item["id"])
        return rows

    def get_document(self, document_id: str) -> dict[str, Any]:
        if document_id not in self.documents:
            raise KeyError(document_id)
        return self._detail(document_id)

    def create_document(self, fields: dict[str, Any], *, sensitive_storage_approved: bool = False) -> dict[str, Any]:
        with self._lock:
            document_type = str(fields.get("type") or "")
            if document_type not in ALLOWED_NOTE_TYPES:
                raise SourceStorageError("unsupported_document_type")
            document_id = fields.get("id") or self._allocate_locked(document_type)
            if not isinstance(document_id, str) or not _CLIENT_ID.match(document_id):
                raise SourceStorageError("invalid_document_id")
            if document_id in self.documents:
                raise SourceStorageError("document_id_taken")
            document = self._build(document_id, fields)
            self._require_storage(document, sensitive_storage_approved=sensitive_storage_approved)
            self.documents[document_id] = document
            self.dispositions[document_id] = fields.get("disposition")
            self._remember(document, "create")
            return self._detail(document_id)

    def save_draft(
        self,
        document_id: str,
        fields: dict[str, Any],
        *,
        sensitive_storage_approved: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            if document_id not in self.documents:
                raise KeyError(document_id)
            if fields.get("id") not in {None, document_id}:
                raise SourceStorageError("document_id_immutable")
            expected = fields.get("storage_version")
            if expected is not None and expected != self.storage_versions.get(document_id, 0):
                raise SourceStorageError("version_conflict")
            document = self._build(document_id, fields, existing=self.documents[document_id])
            self._require_storage(document, sensitive_storage_approved=sensitive_storage_approved)
            self.documents[document_id] = document
            if "disposition" in fields:
                self.dispositions[document_id] = fields.get("disposition")
            self._remember(document, "draft")
            return self._detail(document_id)

    def save_review(self, document_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        """Store one administrator review. Title, body, and source do not change."""
        with self._lock:
            document = self.documents.get(document_id)
            if document is None:
                raise KeyError(document_id)
            merged = {
                **document.model_dump(),
                "publication_categories": list(fields["publication_categories"]),
                "third_party": "anonymized" if fields["third_party_confirmed"] else None,
                "disposition": fields["disposition"],
                "storage_version": fields["storage_version"],
            }
            return self.save_draft(document_id, merged, sensitive_storage_approved=True)

    def review_rows(self) -> list[dict[str, Any]]:
        policy = self.policy or {}
        approved = set(policy.get("approved_categories") or [])
        rows = []
        for document_id in sorted(self.documents):
            document = self.documents[document_id]
            result = self.validate_publication(document_id)
            rows.append(
                {
                    "id": document_id,
                    "type": document.type,
                    "title": document.title,
                    "review_status": document.review_status,
                    "legacy_approval": document.approval,
                    "disposition": self.dispositions.get(document_id),
                    "publication_categories": list(document.publication_categories),
                    "category_candidates": [
                        item for item in candidate_publication_categories(document.type) if item in approved
                    ],
                    "third_party_confirmed": document.third_party == "anonymized",
                    "errors": result["errors"],
                    "ready": result["ok"] and self._batch_blocked(document_id) is None,
                    "batch_blocked": self._batch_blocked(document_id),
                    "published": document_id in self.published,
                    "unchanged": self._publication_current(document_id),
                    "storage_version": self.storage_versions.get(document_id, 0),
                }
            )
        return rows

    def restore_profile(self, fields: dict[str, Any], relations: list[DocumentRelation]) -> dict[str, Any]:
        """Create the reviewed profile and its relations in one change."""
        with self._lock:
            created = self.create_document(fields)
            for relation in relations:
                if relation.source_id in self.documents and relation.target_id in self.documents:
                    self.draft_relations.setdefault(relation.relation_key, relation)
            return self._detail(created["id"])

    def history_for(self, document_id: str) -> list[dict[str, Any]]:
        if document_id not in self.documents:
            raise KeyError(document_id)
        return list(self.history.get(document_id, []))

    def revisions_for(self, document_id: str) -> list[dict[str, Any]]:
        if document_id not in self.documents:
            raise KeyError(document_id)
        return list(self.revision_snapshots.get(document_id, []))

    def _require_storage(self, document: KnowledgeDocument, *, sensitive_storage_approved: bool) -> None:
        approved = {document.id} if sensitive_storage_approved else set()
        decision = classify_storage(document, None, sensitive_storage_approved=approved)
        if decision.storage in {"exclude", "pending_sensitive_approval"}:
            raise SourceStorageError(decision.reasons[0])

    def _build(
        self,
        document_id: str,
        fields: dict[str, Any],
        *,
        existing: KnowledgeDocument | None = None,
    ) -> KnowledgeDocument:
        """Build a draft. Fields the editor does not send keep their stored value."""
        source: object = list(fields.get("source") or [])
        sensitive_public = fields.get("sensitive_public")
        if existing is not None:
            if source == list(existing.source):
                if existing.source_form == "string" and len(existing.source) == 1:
                    source = existing.source[0]
                elif existing.source_form == "missing":
                    source = None
            if sensitive_public is None:
                sensitive_public = existing.sensitive_public
        return build_knowledge_document(
            document_id=document_id,
            document_type=str(fields.get("type") or ""),
            title=str(fields.get("title") or ""),
            body=str(fields.get("body") or ""),
            source=source,
            visibility=fields.get("visibility"),
            verified=fields.get("verified"),
            review_status=fields.get("review_status"),
            approval=fields.get("approval"),
            verification_scope=fields.get("verification_scope"),
            retrieval_policy=fields.get("retrieval_policy"),
            sensitive_public=sensitive_public,
            related=None if existing is None else list(existing.related),
            links=None if existing is None else list(existing.links),
            extra_metadata=None if existing is None else dict(existing.extra_metadata),
            publication_categories=list(fields.get("publication_categories") or []),
            third_party=fields.get("third_party"),
        )

    def _allocate_locked(self, document_type: str) -> str:
        prefix = _ID_PREFIX.get(document_type)
        if prefix is None:
            raise SourceStorageError("unsupported_document_type")
        pattern = re.compile(rf"^{prefix}-(\d+)$")
        numbers = []
        for document_id in self.documents:
            match = pattern.match(document_id)
            if match:
                numbers.append(int(match.group(1)))
        number = max(numbers, default=0) + 1
        while True:
            candidate = f"{prefix}-{number:03d}"
            if candidate not in self.documents:
                return candidate
            number += 1

    def _detail(self, document_id: str) -> dict[str, Any]:
        document = self.documents[document_id]
        published = self.published.get(document_id)
        return {
            "id": document.id,
            "type": document.type,
            "title": document.title,
            "body": document.body,
            "source": list(document.source),
            "verification_scope": document.verification_scope,
            "publication_categories": list(document.publication_categories),
            "review_status": document.review_status,
            "visibility": document.visibility,
            "verified": document.verified,
            "approval": document.approval,
            "retrieval_policy": document.retrieval_policy,
            "third_party": document.third_party,
            "disposition": self.dispositions.get(document_id),
            "content_hash": document.content_hash,
            "embedding_input_hash": document.embedding_input_hash,
            "published": published is not None,
            "published_revision": self._revision_number(document_id),
            "published_title": None if published is None else published.title,
            "storage_version": self.storage_versions.get(document_id, 0),
            "relations": [
                self._relation_view(document_id, relation)
                for relation in self._relations_touching(document_id)
            ],
        }

    def _remember(self, document: KnowledgeDocument, action: str) -> None:
        self.history.setdefault(document.id, []).append(
            {
                "action": action,
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "title": document.title,
                "body": document.body,
                "content_hash": document.content_hash,
                "embedding_input_hash": document.embedding_input_hash,
                "revision": self._revision_number(document.id),
            }
        )

    def _revision_number(self, document_id: str) -> int | None:
        items = [item for item in self.revisions.get(document_id) or [] if item.published]
        if not items:
            return None
        return items[-1].revision

_memory: MemorySourceRepository | None = None


def source_backend_name() -> str:
    """Memory is the explicit development and test store.

    Operational runtime always selects Neo4j. It does not fall back to memory
    when the database is missing.
    """

    if os.environ.get("KNOWLEDGE_RUNTIME") == "operational":
        return "neo4j"
    return os.environ.get("KNOWLEDGE_SOURCE_BACKEND", "memory")


def get_source_repository():
    """Return the memory store or the Neo4j store. Never substitute one for the other."""
    if source_backend_name() == "neo4j":
        from app.knowledge.neo4j_persistent import open_persistent_source

        return open_persistent_source()
    if source_backend_name() != "memory":
        raise SourceStorageError("unknown_source_backend")
    return get_memory_repository()


def get_memory_repository() -> MemorySourceRepository:
    global _memory
    if _memory is None:
        _memory = MemorySourceRepository()
    return _memory


def reset_source_repository() -> MemorySourceRepository:
    global _memory
    _memory = MemorySourceRepository()
    return _memory
