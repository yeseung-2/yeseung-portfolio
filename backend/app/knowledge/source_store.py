"""In-process source repository for the management layer.

Drafts stay separate from the last published revision. Saving a draft does
not embed and does not change the public projection. Live Neo4j writes are
not performed here. The default embedder does not load BGE-M3 weights.
"""

from __future__ import annotations

import copy
import os
import re
import threading
from datetime import datetime, timezone
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field

from app.ingestion.change_detection import NoteManifestEntry, SyncManifest, diff_manifest
from app.ingestion.incremental import build_incremental_plan
from app.ingestion.schema_allowlist import (
    ALLOWED_NOTE_TYPES,
    ALLOWED_RELATION_TYPES,
    MANAGEMENT_RELATION_TYPES,
)
from app.knowledge.models import (
    DocumentRelation,
    DocumentRevision,
    KnowledgeDocument,
    build_knowledge_document,
    build_relation,
    next_revision,
)
from app.knowledge.legacy import candidate_publication_categories
from app.knowledge.publication import evaluate_document, evaluate_relations
from app.knowledge.review_service import ReviewProgressEntry, review_corpus
from app.knowledge.sanitizer import retrieval_text, retrieval_text_hash
from app.knowledge.source_transfer import classify_storage

Embedder = Callable[[str], list[float]]

CACHE_LIMIT = "in_flight_chat_requests_and_retrieval_cache_are_not_invalidated"
_ID_PREFIX = {
    "activities": "ACT",
    "awards": "AWD",
    "career": "CAR",
    "career_vision": "VIS",
    "certifications": "CERT",
    "education": "EDU",
    "feedback": "FB",
    "problem_solving": "PS",
    "profile": "PRO",
    "project_contribution": "PCON",
    "projects": "PRJ",
    "skills": "SKL",
    "training": "TRN",
    "values": "VAL",
}
_CLIENT_ID = re.compile(r"^[A-Z][A-Z0-9]*-[A-Z0-9]+(?:-[A-Z0-9]+)*$")
_SLUG = re.compile(r"^[a-z0-9-]{1,80}$")


class SourceStorageError(Exception):
    def __init__(self, code: str, details: list[str] | None = None) -> None:
        self.code = code
        self.details = list(details or [])
        super().__init__(code)


class PublishConflict(SourceStorageError):
    pass


class PortfolioRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    title: str
    summary: str = ""
    description: str | None = None
    role: str | None = None
    stage: str | None = None
    document_ids: list[str] = Field(default_factory=list)
    outcomes: list[dict[str, Any]] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    image_url: str | None = None
    links: list[dict[str, str]] = Field(default_factory=list)
    display_order: int = 0
    featured: bool = False
    public_enabled: bool = False
    consistency_errors: list[str] = Field(default_factory=list)


def stand_in_embedder(text: str) -> list[float]:
    """Deterministic vector used when weights are not loaded.

    This is not a BGE-M3 embedding. Callers record the model id separately
    so a later real revision is not treated as compatible.
    """

    del text
    return [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]


BATCH_EXCLUDED_IDS = frozenset({"PRJ-VERIFY-0704F"})


def run_publish_batch(
    store: Any,
    view: "MemorySourceRepository",
    document_ids: list[str],
    embed_many: Callable[[list[str]], list[list[float]]],
    options: dict[str, Any],
) -> list[dict[str, Any]]:
    """Publish approved documents one transaction each, with one embedding call.

    ``view`` is the state read before the batch. A document edited after that
    read asks for text that was not embedded and fails with a conflict.
    """

    results: dict[str, dict[str, Any]] = {}
    texts: dict[str, str] = {}
    for document_id in dict.fromkeys(document_ids):
        if document_id not in view.documents:
            results[document_id] = {"status": "failed", "errors": ["document_not_found"]}
            continue
        blocked = view._batch_blocked(document_id)
        checked = store.validate_publication(document_id) if blocked is None else {"ok": False, "errors": [blocked]}
        if not checked["ok"]:
            results[document_id] = {"status": "failed", "errors": checked["errors"]}
        elif view._publication_current(document_id):
            results[document_id] = {"status": "unchanged", "errors": []}
        else:
            results[document_id] = {"status": "pending", "errors": []}
            text = view.embed_text_for_publish(
                document_id,
                embedding_model=options["embedding_model"],
                embedding_revision=options["embedding_revision"],
            )
            if text is not None:
                texts[document_id] = text
    vectors: dict[str, list[float]] = {}
    if texts:
        unique = list(dict.fromkeys(texts.values()))
        vectors = dict(zip(unique, embed_many(unique), strict=True))

    def cached(text: str) -> list[float]:
        if text not in vectors:
            raise SourceStorageError("version_conflict")
        return vectors[text]

    for document_id, row in results.items():
        if row["status"] != "pending":
            continue
        try:
            published = store.publish(document_id, embedder=cached, **options)
            row.update(status="published", embedded=published["embedded"])
        except SourceStorageError as exc:
            row.update(status="failed", errors=[exc.code, *exc.details])
    return [{"id": document_id, **row} for document_id, row in results.items()]


class MemorySourceRepository:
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

    def _batch_blocked(self, document_id: str) -> str | None:
        """Batch publishing needs an explicit approval. It never infers one."""
        if document_id in BATCH_EXCLUDED_IDS:
            return "batch_excluded"
        if self.documents[document_id].review_status != "source_reviewed":
            return "review_pending"
        if self.dispositions.get(document_id) != "approve":
            return "disposition_not_approved"
        return None

    def _publication_current(self, document_id: str) -> bool:
        """True when publishing again would change neither content nor relations."""
        document, published = self.documents[document_id], self.published.get(document_id)
        if published is None or document != published:
            return False
        rag = document.retrieval_policy == "rag"
        current = {
            key
            for key, value in self.published_relations.items()
            if document_id in {value.source_id, value.target_id}
        }
        wanted = {relation.relation_key for relation in self._candidate_relations(document_id, rag)}
        return current == wanted

    def publish_batch(self, document_ids: list[str], *, embed_many: Callable[[list[str]], list[list[float]]], **options: Any) -> list[dict[str, Any]]:
        return run_publish_batch(self, self, document_ids, embed_many, options)

    def restore_profile(self, fields: dict[str, Any], relations: list[DocumentRelation]) -> dict[str, Any]:
        """Create the reviewed profile and its relations in one change."""
        with self._lock:
            created = self.create_document(fields)
            for relation in relations:
                if relation.source_id in self.documents and relation.target_id in self.documents:
                    self.draft_relations.setdefault(relation.relation_key, relation)
            return self._detail(created["id"])

    def add_relation(self, document_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if document_id not in self.documents:
                raise KeyError(document_id)
            relation = self._relation_from_fields(document_id, fields)
            if relation.source_id not in self.documents or relation.target_id not in self.documents:
                raise SourceStorageError("missing_relation_target")
            if relation.relation_key in self.draft_relations:
                raise SourceStorageError("duplicate_relation")
            self.draft_relations[relation.relation_key] = relation
            self._remember(self.documents[document_id], "relation_add")
            return self._relation_view(document_id, relation)

    def delete_relation(self, document_id: str, relation_key: str) -> None:
        with self._lock:
            relation = self.draft_relations.get(relation_key)
            if relation is None or document_id not in {relation.source_id, relation.target_id}:
                raise KeyError(relation_key)
            self.draft_relations.pop(relation_key)
            self._remember(self.documents[document_id], "relation_delete")

    def list_relations(self) -> list[dict[str, Any]]:
        rows = []
        for relation in self.draft_relations.values():
            rows.append(self._relation_view(relation.source_id, relation))
        rows.sort(key=lambda item: item["relation_key"])
        return rows

    def history_for(self, document_id: str) -> list[dict[str, Any]]:
        if document_id not in self.documents:
            raise KeyError(document_id)
        return list(self.history.get(document_id, []))

    def revisions_for(self, document_id: str) -> list[dict[str, Any]]:
        if document_id not in self.documents:
            raise KeyError(document_id)
        return list(self.revision_snapshots.get(document_id, []))

    def validate_publication(self, document_id: str) -> dict[str, Any]:
        document = self.documents.get(document_id)
        if document is None:
            raise KeyError(document_id)
        if not self.policy or not self.policy.get("approved_categories"):
            return {"ok": False, "errors": ["publication_policy_missing"], "embedded": False}
        decision = evaluate_document(document, self.policy)
        relations = self._candidate_relations(document_id, decision.rag_accepted)
        documents, decisions = self._decision_scope(document, decision)
        relation_errors = [
            item.relation_key
            for item in evaluate_relations(relations, documents, decisions)
            if not item.accepted
        ]
        errors = list(decision.errors)
        if relation_errors:
            errors.append("relation_rejected")
        withheld = self._withheld(document_id)
        if withheld:
            errors.append(withheld)
        return {
            "ok": (decision.rag_accepted or decision.display_accepted) and not relation_errors and not withheld,
            "errors": errors,
            "rag_accepted": decision.rag_accepted,
            "display_accepted": decision.display_accepted,
            "embedded": False,
        }

    def _withheld(self, document_id: str) -> str | None:
        """A held or excluded review disposition is not a publication approval."""
        disposition = self.dispositions.get(document_id)
        return f"disposition_{disposition}" if disposition in {"hold", "exclude"} else None

    def assess_existing_retrieval(self, document_id: str) -> dict[str, Any]:
        del document_id
        raise SourceStorageError("link_requires_neo4j")

    def link_existing_retrieval(self, document_id: str, *, confirm_checks: list[str], embedder=None) -> dict[str, Any]:
        del document_id, confirm_checks, embedder
        raise SourceStorageError("link_requires_neo4j")

    def publish(
        self,
        document_id: str,
        *,
        embedder: Embedder,
        embedding_model: str | None = None,
        embedding_revision: str | None = None,
        expected_dim: int | None = None,
        weights_loaded: bool = False,
    ) -> dict[str, Any]:
        model = embedding_model or self.embedding_model
        revision = embedding_revision or self.embedding_revision
        dimension = self.expected_dim if expected_dim is None else expected_dim
        acquired = False
        snapshot: dict[str, Any] | None = None
        try:
            with self._lock:
                if document_id in self._publishing:
                    raise PublishConflict("publish_in_progress")
                if document_id not in self.documents:
                    raise KeyError(document_id)
                self._publishing.add(document_id)
                acquired = True
                document = self.documents[document_id]
                snapshot = self._snapshot(document_id)
                policy = self.policy
                previous = self.published.get(document_id)
                previous_chunk = self._chunk_for(document_id)
            if not policy or not policy.get("approved_categories"):
                raise SourceStorageError("publication_policy_missing")
            decision = evaluate_document(document, policy)
            if self._withheld(document_id):
                raise SourceStorageError("publication_rejected")
            if not decision.rag_accepted and not decision.display_accepted:
                raise SourceStorageError("publication_rejected")
            relations = self._candidate_relations(document_id, decision.rag_accepted)
            documents, decisions = self._decision_scope(document, decision)
            if any(not item.accepted for item in evaluate_relations(relations, documents, decisions)):
                raise SourceStorageError("relation_rejected")
            embed_ids = self._incremental_embed_ids(previous, document)
            should_embed = decision.rag_accepted and self._needs_embedding(
                document, previous_chunk, model, revision
            )
            vector = None
            if should_embed:
                vector = list(embedder(retrieval_text(document.title, document.body)))
                self.embed_calls.append(document.id)
                if dimension is not None and len(vector) != dimension:
                    raise SourceStorageError("embedding_dimension_mismatch")
            if self.fail_before_commit:
                raise SourceStorageError("injected_write_failure")
            with self._lock:
                self._apply_publication(
                    document,
                    decision_rag=decision.rag_accepted,
                    relations=relations,
                    vector=vector,
                    embedding_model=model,
                    embedding_revision=revision,
                    reuse_chunk=previous_chunk if not should_embed else None,
                )
                if self.fail_verification or not self._verify(document, decision.rag_accepted, model, revision):
                    raise SourceStorageError("publish_verification_failed")
                self._refresh_projects_locked()
                self._remember(document, "publish")
            return {
                "ok": True,
                "document_id": document.id,
                "embedded": should_embed,
                "embedding_model": model,
                "embedding_revision": revision,
                "weights_loaded": weights_loaded,
                "incremental_embed_ids": sorted(embed_ids),
                "cache_limit": CACHE_LIMIT,
                "published_revision": self._revision_number(document.id),
            }
        except Exception:
            if snapshot is not None:
                with self._lock:
                    self._restore(document_id, snapshot)
            raise
        finally:
            if acquired:
                with self._lock:
                    self._publishing.discard(document_id)

    def unpublish(self, document_id: str) -> dict[str, Any]:
        acquired = False
        snapshot: dict[str, Any] | None = None
        try:
            with self._lock:
                if document_id in self._publishing:
                    raise PublishConflict("publish_in_progress")
                if document_id not in self.documents:
                    raise KeyError(document_id)
                if document_id not in self.published:
                    # A linked note that was never published must not be deleted here.
                    raise SourceStorageError("document_not_published")
                self._publishing.add(document_id)
                acquired = True
                snapshot = self._snapshot(document_id)
                self.published.pop(document_id, None)
                self.progress.pop(document_id, None)
                self._remove_projection(document_id)
                self.published_relations = {
                    key: value
                    for key, value in self.published_relations.items()
                    if document_id not in {value.source_id, value.target_id}
                }
                if self.fail_verification:
                    raise SourceStorageError("publish_verification_failed")
                self._refresh_projects_locked()
                self._remember(self.documents[document_id], "unpublish")
            return {"ok": True, "document_id": document_id, "cache_limit": CACHE_LIMIT}
        except Exception:
            if snapshot is not None:
                with self._lock:
                    self._restore(document_id, snapshot)
            raise
        finally:
            if acquired:
                with self._lock:
                    self._publishing.discard(document_id)

    def save_project(self, fields: dict[str, Any]) -> PortfolioRecord:
        slug = str(fields.get("slug") or "")
        if not _SLUG.match(slug):
            raise SourceStorageError("invalid_project_slug")
        image = fields.get("image_url")
        if image is not None and (not isinstance(image, str) or not image.startswith("https://") or any(c in image for c in " \n\r")):
            raise SourceStorageError("invalid_image_reference")
        record = PortfolioRecord(
            slug=slug,
            title=str(fields.get("title") or "").strip(),
            summary=str(fields.get("summary") or ""),
            description=fields.get("description"),
            role=fields.get("role"),
            stage=fields.get("stage"),
            document_ids=list(fields.get("document_ids") or []),
            outcomes=list(fields.get("outcomes") or []),
            skills=[str(item).strip() for item in fields.get("skills") or [] if str(item).strip()],
            image_url=image,
            links=list(fields.get("links") or []),
            display_order=int(fields.get("display_order") or 0),
            featured=bool(fields.get("featured")),
        )
        if not record.title or not record.document_ids:
            raise SourceStorageError("project_fields_missing")
        with self._lock:
            self.projects[slug] = record
            self._refresh_projects_locked()
            return self.projects[slug]

    def transfer_inputs(self) -> tuple[list[KnowledgeDocument], list[DocumentRelation]]:
        return list(self.documents.values()), list(self.draft_relations.values())

    def list_projects(self) -> list[PortfolioRecord]:
        return sorted(self.projects.values(), key=lambda item: (not item.featured, item.display_order, item.slug))

    def published_documents(self) -> list[KnowledgeDocument]:
        return [self.published[key] for key in sorted(self.published)]

    def published_relation_list(self) -> list[DocumentRelation]:
        return [self.published_relations[key] for key in sorted(self.published_relations)]

    def published_progress(self) -> dict[str, ReviewProgressEntry]:
        return dict(self.progress)

    def published_chunk_ids_containing(self, query: str) -> list[str]:
        needle = query.casefold()
        found = {
            str(chunk["note_id"])
            for chunk in self.chunks.values()
            if chunk["note_id"] in self.published and needle in str(chunk.get("text") or "").casefold()
        }
        return sorted(found)

    def public_display_payload(self) -> dict[str, Any] | None:
        if not self.projects:
            return None
        projects = []
        for record in self.list_projects():
            if not record.public_enabled:
                continue
            projects.append(
                {
                    "slug": record.slug,
                    "title": record.title,
                    "summary": record.summary,
                    "description": record.description,
                    "role": record.role,
                    "stage": record.stage,
                    "document_ids": list(record.document_ids),
                    "outcomes": [
                        {"text": item["text"], "scope": item["scope"], "verified": bool(item.get("verified"))}
                        for item in record.outcomes
                        if item.get("text") and item.get("scope") in {"personal", "team"}
                    ],
                    "skills": list(record.skills),
                    "image_url": record.image_url,
                    "links": list(record.links),
                    "display_order": record.display_order,
                    "featured": record.featured,
                }
            )
        return {"synthetic": False, "projects": projects}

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

    def _relations_touching(self, document_id: str) -> list[DocumentRelation]:
        return [
            relation
            for relation in self.draft_relations.values()
            if document_id in {relation.source_id, relation.target_id}
        ]

    def _relation_from_fields(self, document_id: str, fields: dict[str, Any]) -> DocumentRelation:
        relation_type = str(fields.get("relation_type") or "")
        if relation_type not in MANAGEMENT_RELATION_TYPES:
            raise SourceStorageError("unsupported_relation_type")
        target_id = str(fields.get("target_id") or "")
        direction = fields.get("direction")
        if direction == "outgoing":
            source_id, other_id = document_id, target_id
        elif direction == "incoming":
            source_id, other_id = target_id, document_id
        else:
            raise SourceStorageError("invalid_relation_direction")
        return build_relation(
            source_id=source_id,
            relation_type=relation_type,
            target_id=other_id,
            status=str(fields.get("status") or "source_reviewed"),
            basis=str(fields.get("basis") or ""),
        )

    def _relation_view(self, document_id: str, relation: DocumentRelation) -> dict[str, Any]:
        if relation.source_id == document_id:
            direction = "outgoing"
            other = relation.target_id
        else:
            direction = "incoming"
            other = relation.source_id
        return {
            "relation_key": relation.relation_key,
            "source_id": relation.source_id,
            "target_id": relation.target_id,
            "other_id": other,
            "relation_type": relation.relation_type,
            "direction": direction,
            "status": relation.status,
            "basis": relation.basis,
        }

    def _candidate_relations(self, document_id: str, rag: bool) -> list[DocumentRelation]:
        if not rag:
            return []
        # A linked note is not a published endpoint until its document is published.
        ready = (set(self.notes) & set(self.published)) | {document_id}
        chosen = []
        for relation in self._relations_touching(document_id):
            if relation.relation_type not in ALLOWED_RELATION_TYPES:
                continue
            # A pending relation stays a draft. It does not hold back its documents.
            if relation.status != "source_reviewed":
                continue
            if relation.source_id in ready and relation.target_id in ready:
                chosen.append(relation)
        return chosen

    def _decision_scope(self, document: KnowledgeDocument, decision):
        documents = [document]
        decisions = [decision]
        seen = {document.id}
        for relation in self._candidate_relations(document.id, decision.rag_accepted):
            for endpoint in (relation.source_id, relation.target_id):
                if endpoint in seen:
                    continue
                other = self.published.get(endpoint)
                if other is None or self.policy is None:
                    continue
                seen.add(endpoint)
                documents.append(other)
                decisions.append(evaluate_document(other, self.policy))
        return documents, decisions

    def _incremental_embed_ids(
        self,
        previous: KnowledgeDocument | None,
        document: KnowledgeDocument,
    ) -> set[str]:
        old = None
        if previous is not None:
            old = SyncManifest(
                schema_version="1",
                notes={
                    document.id: NoteManifestEntry(
                        note_id=document.id,
                        content_hash=retrieval_text_hash(previous.title, previous.body),
                        metadata_hash=previous.metadata_hash,
                        visibility=previous.visibility or "",
                        verified=bool(previous.verified),
                    )
                },
            )
        new = SyncManifest(
            schema_version="1",
            notes={
                document.id: NoteManifestEntry(
                    note_id=document.id,
                    content_hash=retrieval_text_hash(document.title, document.body),
                    metadata_hash=document.metadata_hash,
                    visibility=document.visibility or "",
                    verified=bool(document.verified),
                )
            },
        )
        plan = build_incremental_plan(diff_manifest(old, new))
        return set(plan.embed_note_ids)

    def _apply_publication(
        self,
        document: KnowledgeDocument,
        *,
        decision_rag: bool,
        relations: list[DocumentRelation],
        vector: list[float] | None,
        embedding_model: str,
        embedding_revision: str,
        reuse_chunk: dict[str, Any] | None,
    ) -> None:
        self.published[document.id] = document
        revision = next_revision(document, self.revisions.get(document.id, []))
        self.revisions.setdefault(document.id, []).append(revision)
        self.revision_snapshots.setdefault(document.id, []).append(
            {
                "revision": revision.revision,
                "title": document.title,
                "body": document.body,
                "content_hash": document.content_hash,
                "embedding_input_hash": document.embedding_input_hash,
            }
        )
        records, _unused = review_corpus([document], relations, self.policy or {})
        required = list(records[0].required_decisions) if records else []
        self.progress[document.id] = ReviewProgressEntry(
            document_id=document.id,
            disposition="approve",
            accepted_decisions=required,
        )
        self.published_relations = {
            key: value
            for key, value in self.published_relations.items()
            if document.id not in {value.source_id, value.target_id}
        }
        if decision_rag:
            text = retrieval_text(document.title, document.body)
            text_hash = retrieval_text_hash(document.title, document.body)
            self.notes[document.id] = {
                "id": document.id,
                "title": document.title,
                "embedding_input_hash": text_hash,
            }
            chunk_id = f"{document.id}::chunk-0"
            if vector is not None:
                chunk = {
                    "id": chunk_id,
                    "note_id": document.id,
                    "text": text,
                    "embedding": vector,
                    "embedding_model": embedding_model,
                    "embedding_revision": embedding_revision,
                    "embedding_input_hash": text_hash,
                }
            elif reuse_chunk is not None:
                chunk = dict(reuse_chunk)
                chunk["text"] = text
                chunk["embedding_input_hash"] = text_hash
            else:
                chunk = None
            self._remove_chunks(document.id)
            if chunk is not None:
                self.chunks[chunk_id] = chunk
            self.semantic = {
                key: value
                for key, value in self.semantic.items()
                if value.get("source_id") != document.id and value.get("target_id") != document.id
            }
            for relation in relations:
                self.published_relations[relation.relation_key] = relation
                if relation.relation_type in ALLOWED_RELATION_TYPES and relation.status == "source_reviewed":
                    self.semantic[relation.relation_key] = {
                        "source_id": relation.source_id,
                        "target_id": relation.target_id,
                        "relation_type": relation.relation_type,
                    }
        else:
            self._remove_projection(document.id)

    def _verify(
        self,
        document: KnowledgeDocument,
        rag: bool,
        embedding_model: str,
        embedding_revision: str,
    ) -> bool:
        if rag:
            chunk = self._chunk_for(document.id)
            note = self.notes.get(document.id)
            if note is None or chunk is None:
                return False
            if chunk.get("embedding_input_hash") != retrieval_text_hash(document.title, document.body):
                return False
            if chunk.get("embedding_model") != embedding_model:
                return False
            if chunk.get("embedding_revision") != embedding_revision:
                return False
            if not chunk.get("embedding"):
                return False
            extras = [
                item
                for item in self.chunks.values()
                if item.get("note_id") == document.id and item.get("id") != chunk.get("id")
            ]
            if extras:
                return False
            return True
        return document.id not in self.notes and self._chunk_for(document.id) is None

    def _chunk_for(self, document_id: str) -> dict[str, Any] | None:
        for chunk in self.chunks.values():
            if chunk.get("note_id") == document_id:
                return chunk
        return None

    def _remove_chunks(self, document_id: str) -> None:
        self.chunks = {
            key: value for key, value in self.chunks.items() if value.get("note_id") != document_id
        }

    def _remove_projection(self, document_id: str) -> None:
        self.notes.pop(document_id, None)
        self._remove_chunks(document_id)
        self.semantic = {
            key: value
            for key, value in self.semantic.items()
            if value.get("source_id") != document_id and value.get("target_id") != document_id
        }

    def _snapshot(self, document_id: str) -> dict[str, Any]:
        return {
            "published": copy.deepcopy(self.published.get(document_id)),
            "progress": copy.deepcopy(self.progress.get(document_id)),
            "note": copy.deepcopy(self.notes.get(document_id)),
            "chunks": copy.deepcopy(
                {key: value for key, value in self.chunks.items() if value.get("note_id") == document_id}
            ),
            "semantic": copy.deepcopy(
                {
                    key: value
                    for key, value in self.semantic.items()
                    if value.get("source_id") == document_id or value.get("target_id") == document_id
                }
            ),
            "published_relations": copy.deepcopy(
                {
                    key: value
                    for key, value in self.published_relations.items()
                    if document_id in {value.source_id, value.target_id}
                }
            ),
            "revisions": copy.deepcopy(self.revisions.get(document_id)),
            "snapshots": copy.deepcopy(self.revision_snapshots.get(document_id)),
            "projects": copy.deepcopy(self.projects),
            "history_len": len(self.history.get(document_id, [])),
        }

    def _restore(self, document_id: str, snapshot: dict[str, Any]) -> None:
        if snapshot["published"] is None:
            self.published.pop(document_id, None)
        else:
            self.published[document_id] = snapshot["published"]
        if snapshot["progress"] is None:
            self.progress.pop(document_id, None)
        else:
            self.progress[document_id] = snapshot["progress"]
        if snapshot["note"] is None:
            self.notes.pop(document_id, None)
        else:
            self.notes[document_id] = snapshot["note"]
        self._remove_chunks(document_id)
        self.chunks.update(snapshot["chunks"])
        self.semantic = {
            key: value
            for key, value in self.semantic.items()
            if value.get("source_id") != document_id and value.get("target_id") != document_id
        }
        self.semantic.update(snapshot["semantic"])
        self.published_relations = {
            key: value
            for key, value in self.published_relations.items()
            if document_id not in {value.source_id, value.target_id}
        }
        self.published_relations.update(snapshot["published_relations"])
        if snapshot["revisions"] is None:
            self.revisions.pop(document_id, None)
        else:
            self.revisions[document_id] = snapshot["revisions"]
        if snapshot["snapshots"] is None:
            self.revision_snapshots.pop(document_id, None)
        else:
            self.revision_snapshots[document_id] = snapshot["snapshots"]
        self.projects = snapshot["projects"]
        history = self.history.get(document_id, [])
        self.history[document_id] = history[: snapshot["history_len"]]

    def _refresh_projects_locked(self) -> None:
        for slug, record in list(self.projects.items()):
            errors = self._project_errors(record)
            self.projects[slug] = record.model_copy(
                update={"public_enabled": not errors, "consistency_errors": errors}
            )

    def _project_errors(self, record: PortfolioRecord) -> list[str]:
        errors: list[str] = []
        texts: list[str] = []
        for document_id in record.document_ids:
            document = self.published.get(document_id)
            if document is None:
                errors.append("linked_document_not_published")
                continue
            texts.append(f"{document.title}\n{document.body}")
        haystack = "\n".join(texts).casefold()
        for skill in record.skills:
            if skill.casefold() not in haystack:
                errors.append("skill_not_in_source")
        return list(dict.fromkeys(errors))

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

    def embed_text_for_publish(
        self,
        document_id: str,
        *,
        embedding_model: str,
        embedding_revision: str,
    ) -> str | None:
        """Return embedding input when this publication must call the model.

        Display-only changes and unchanged input return None. The method does
        not write and does not call an embedder.
        """

        document = self.documents.get(document_id)
        if document is None:
            raise KeyError(document_id)
        policy = self.policy
        if not policy or not policy.get("approved_categories"):
            return None
        decision = evaluate_document(document, policy)
        if not decision.rag_accepted:
            return None
        if self._withheld(document_id):
            return None
        if self._needs_embedding(document, self._chunk_for(document_id), embedding_model, embedding_revision):
            return retrieval_text(document.title, document.body)
        return None

    def _needs_embedding(
        self,
        document: KnowledgeDocument,
        chunk: dict[str, Any] | None,
        model: str,
        revision: str,
    ) -> bool:
        """The stored vector is reused only for the same text, model, and revision."""
        return (
            chunk is None
            or not chunk.get("embedding")
            or chunk.get("embedding_model") != model
            or chunk.get("embedding_revision") != revision
            or chunk.get("embedding_input_hash") != retrieval_text_hash(document.title, document.body)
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
