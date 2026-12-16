"""Publishing: validation, embedding, projection writes, verification, and rollback.

Mixed into ``MemorySourceRepository``; methods read its state through ``self``.
"""

from __future__ import annotations

import copy
from typing import Any, Callable

from app.ingestion.change_detection import NoteManifestEntry, SyncManifest, diff_manifest
from app.ingestion.incremental import build_incremental_plan
from app.ingestion.schema_allowlist import ALLOWED_RELATION_TYPES
from app.knowledge.models import DocumentRelation, KnowledgeDocument, next_revision
from app.knowledge.publication import evaluate_document, evaluate_relations
from app.knowledge.review_service import ReviewProgressEntry, review_corpus
from app.knowledge.sanitizer import retrieval_text, retrieval_text_hash
from app.knowledge.source_common import (
    Embedder,
    CACHE_LIMIT,
    SourceStorageError,
    PublishConflict,
    BATCH_EXCLUDED_IDS,
    run_publish_batch,
)


class PublicationMixin:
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
