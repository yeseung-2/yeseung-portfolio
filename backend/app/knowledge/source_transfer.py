"""Cloud-storage plan for source documents.

Storage eligibility is separate from publication and from embedding.
This module does not open Neo4j and does not write the vault or review files.
``writes_executed`` stays 0.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.ingestion.schema_allowlist import MANAGEMENT_ONLY_RELATION_TYPES
from app.knowledge.hashing import sha256_text
from app.knowledge.legacy import source_fingerprint
from app.knowledge.models import DocumentRelation, KnowledgeDocument
from app.knowledge.review_service import ReviewProgressEntry
from app.knowledge.sanitizer import restricted_line_codes

StorageAction = Literal["store", "store_without_publication", "exclude", "pending_sensitive_approval"]

_BLOCKING_CODES = frozenset({"resident_registration_number", "credential", "bearer"})
_SENSITIVE_CODES = frozenset({"email", "phone", "date_of_birth", "profile_photo"})
_STORED = frozenset({"store", "store_without_publication"})


class StorageDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    storage: StorageAction
    reasons: list[str]


class PlannedSourceDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    document_type: str
    storage: StorageAction
    reasons: list[str]
    disposition: str | None = None
    publication_applied: bool = False


class PlannedSourceRelation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relation_key: str
    included: bool
    reason: str


class SourceTransferPlan(BaseModel):
    """Sanitized transfer plan. Bodies, paths, and relation evidence are omitted."""

    model_config = ConfigDict(extra="forbid")

    writes_executed: int = 0
    documents: list[PlannedSourceDocument]
    relations: list[PlannedSourceRelation]

    @field_validator("writes_executed")
    @classmethod
    def no_writes(cls, value: int) -> int:
        if value != 0:
            raise ValueError("source_transfer_must_not_record_writes")
        return value

    def summary(self) -> dict[str, object]:
        """Counts and ids only."""
        by_storage: dict[str, list[str]] = {}
        for item in self.documents:
            by_storage.setdefault(item.storage, []).append(item.document_id)
        relation_reasons: dict[str, int] = {}
        included = 0
        for relation in self.relations:
            if relation.included:
                included += 1
            relation_reasons[relation.reason] = relation_reasons.get(relation.reason, 0) + 1
        return {
            "writes_executed": 0,
            "document_count": len(self.documents),
            "relation_count": len(self.relations),
            "storage_counts": {key: len(value) for key, value in sorted(by_storage.items())},
            "stored_ids": sorted(
                by_storage.get("store", []) + by_storage.get("store_without_publication", [])
            ),
            "excluded_ids": sorted(by_storage.get("exclude", [])),
            "pending_sensitive_ids": sorted(by_storage.get("pending_sensitive_approval", [])),
            "held_ids": sorted(
                item.document_id
                for item in self.documents
                if item.disposition == "hold" or "held_review_preserved" in item.reasons
            ),
            "relations_included": included,
            "relations_excluded": len(self.relations) - included,
            "relation_reasons": relation_reasons,
            "publication_applied": 0,
        }


def classify_storage(
    document: KnowledgeDocument,
    entry: ReviewProgressEntry | None = None,
    *,
    sensitive_storage_approved: set[str] | None = None,
) -> StorageDecision:
    """Decide whether a document may be stored. Publication is a later step."""
    approved = sensitive_storage_approved or set()
    if (
        document.id == "PRIVATE-001"
        or document.type == "private"
        or document.visibility == "private"
        or document.retrieval_policy == "excluded"
    ):
        return StorageDecision(document_id=document.id, storage="exclude", reasons=["cloud_excluded"])
    if document.id == "PRO-002":
        if document.id in approved:
            return StorageDecision(
                document_id=document.id,
                storage="store_without_publication",
                reasons=["sensitive_storage_approved"],
            )
        return StorageDecision(
            document_id=document.id,
            storage="pending_sensitive_approval",
            reasons=["sensitive_storage_approval_required"],
        )
    codes = set(restricted_line_codes(f"{document.title}\n{document.body}"))
    if codes & _BLOCKING_CODES:
        return StorageDecision(
            document_id=document.id,
            storage="exclude",
            reasons=["sensitive_review_required"],
        )
    if codes & _SENSITIVE_CODES:
        if document.id in approved:
            return StorageDecision(
                document_id=document.id,
                storage="store_without_publication",
                reasons=["sensitive_storage_approved"],
            )
        return StorageDecision(
            document_id=document.id,
            storage="pending_sensitive_approval",
            reasons=["sensitive_storage_approval_required"],
        )
    disposition = entry.disposition if entry is not None else None
    if disposition == "exclude":
        return StorageDecision(document_id=document.id, storage="exclude", reasons=["review_excluded"])
    if disposition == "hold" or document.review_status == "review_pending":
        return StorageDecision(
            document_id=document.id,
            storage="store_without_publication",
            reasons=["held_review_preserved"],
        )
    return StorageDecision(document_id=document.id, storage="store", reasons=["storage_eligible"])


def build_source_transfer_plan(
    documents: list[KnowledgeDocument],
    relations: list[DocumentRelation],
    progress: dict[str, ReviewProgressEntry] | None = None,
    *,
    sensitive_storage_approved: set[str] | None = None,
) -> SourceTransferPlan:
    """Classify a corpus. The progress mapping is read and not modified."""
    entries = progress or {}
    planned: list[PlannedSourceDocument] = []
    stored: set[str] = set()
    for document in sorted(documents, key=lambda item: item.id):
        entry = entries.get(document.id)
        decision = classify_storage(
            document,
            entry,
            sensitive_storage_approved=sensitive_storage_approved,
        )
        if decision.storage in _STORED:
            stored.add(document.id)
        planned.append(
            PlannedSourceDocument(
                document_id=document.id,
                document_type=document.type,
                storage=decision.storage,
                reasons=list(decision.reasons),
                disposition=entry.disposition if entry is not None else None,
                publication_applied=False,
            )
        )
    planned_relations: list[PlannedSourceRelation] = []
    for relation in sorted(relations, key=lambda item: item.relation_key):
        if relation.source_id not in stored or relation.target_id not in stored:
            planned_relations.append(
                PlannedSourceRelation(
                    relation_key=relation.relation_key,
                    included=False,
                    reason="endpoint_not_stored",
                )
            )
            continue
        reason = (
            "management_only"
            if relation.relation_type in MANAGEMENT_ONLY_RELATION_TYPES
            else "stored_not_published"
        )
        planned_relations.append(
            PlannedSourceRelation(relation_key=relation.relation_key, included=True, reason=reason)
        )
    return SourceTransferPlan(documents=planned, relations=planned_relations)


_EXPECTED_STORED = 85
_EXPECTED_RELATIONS = 120
_EXPECTED_NOTES = 81
_EXPECTED_CHUNKS = 81
_EXPECTED_SEMANTIC = 121
_EXPECTED_PENDING = ("PRO-001", "PRO-002")
_EXPECTED_EXCLUDED = ("PRIVATE-001",)
_EXPECTED_HELD = ("ACT-002", "CAR-002", "PRJ-001-V1", "PRJ-004", "PRJ-006", "PRJ-007")
_FORBIDDEN_STORE = frozenset({"PRO-001", "PRO-002", "PRIVATE-001"})


def approved_plan_metadata_hash(document: KnowledgeDocument) -> str:
    """Hash recorded in the frozen 07-4E plan. This is not the model metadata hash."""
    meta_text = json.dumps(
        {
            "id": document.id,
            "type": document.type,
            "title": document.title,
            "visibility": document.visibility,
            "review_status": document.review_status,
            "retrieval_policy": document.retrieval_policy,
            "approval": document.approval,
            "third_party": document.third_party,
            "publication_categories": document.publication_categories,
            "related": document.related,
            "source": document.source,
            "verified": document.verification_scope,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return sha256_text("source-metadata-v1\n" + meta_text)


def _storage_surface(document: KnowledgeDocument) -> str:
    extra = json.dumps(document.extra_metadata, ensure_ascii=False, sort_keys=True, default=str)
    return "\n".join(
        [
            document.title,
            document.body,
            "\n".join(document.source),
            document.verification_scope or "",
            document.approval or "",
            extra,
            json.dumps(document.publication_categories, ensure_ascii=False),
            json.dumps(document.related, ensure_ascii=False),
            json.dumps(document.links, ensure_ascii=False),
        ]
    )


def approved_transfer_blockers(
    *,
    approved: dict[str, Any],
    documents: list[KnowledgeDocument],
    relations: list[DocumentRelation],
    progress: dict[str, ReviewProgressEntry] | None,
    inventory: dict[str, Any],
) -> list[str]:
    """Reasons to refuse a live source write. Empty means the frozen plan still matches.

    The approved plan file is only read. This function does not write it.
    """

    blockers: list[str] = []
    plan = build_source_transfer_plan(documents, relations, progress)
    summary = plan.summary()
    approved_summary = approved.get("storage_summary") if isinstance(approved.get("storage_summary"), dict) else {}
    stored_ids = list(summary.get("stored_ids") or [])
    approved_counts = approved_summary.get("storage_counts") if isinstance(approved_summary.get("storage_counts"), dict) else {}
    approved_stored_count = int(approved_counts.get("store") or 0) + int(approved_counts.get("store_without_publication") or 0)
    if source_fingerprint(documents, relations) != approved.get("source_fingerprint"):
        blockers.append("source_fingerprint_mismatch")
    if stored_ids != list(approved_summary.get("stored_ids") or []):
        blockers.append("stored_ids_mismatch")
    if len(stored_ids) != _EXPECTED_STORED or approved_stored_count != _EXPECTED_STORED:
        blockers.append("stored_count_mismatch")
    if _FORBIDDEN_STORE & set(stored_ids):
        blockers.append("forbidden_id_in_store_set")
    live_relation_keys = [item.relation_key for item in plan.relations if item.included]
    approved_relation_keys = list(approved.get("relations_included") or [])
    if (
        summary.get("relations_included") != _EXPECTED_RELATIONS
        or approved_summary.get("relations_included") != _EXPECTED_RELATIONS
        or live_relation_keys != approved_relation_keys
    ):
        blockers.append("relation_count_mismatch")
    if list(summary.get("pending_sensitive_ids") or []) != list(_EXPECTED_PENDING):
        blockers.append("pending_sensitive_mismatch")
    if list(approved_summary.get("pending_sensitive_ids") or []) != list(_EXPECTED_PENDING):
        blockers.append("approved_pending_mismatch")
    if list(summary.get("excluded_ids") or []) != list(_EXPECTED_EXCLUDED):
        blockers.append("excluded_ids_mismatch")
    if list(summary.get("held_ids") or []) != list(_EXPECTED_HELD):
        blockers.append("held_ids_mismatch")
    if inventory.get("note_count") != _EXPECTED_NOTES:
        blockers.append("note_count_mismatch")
    if inventory.get("chunk_count") != _EXPECTED_CHUNKS:
        blockers.append("chunk_count_mismatch")
    if inventory.get("semantic_relation_count") != _EXPECTED_SEMANTIC:
        blockers.append("semantic_relation_count_mismatch")
    if inventory.get("note_fingerprint") != approved.get("neo4j_note_fingerprint"):
        blockers.append("note_fingerprint_mismatch")
    if inventory.get("chunk_fingerprint") != approved.get("neo4j_chunk_fingerprint"):
        blockers.append("chunk_fingerprint_mismatch")

    by_id = {document.id: document for document in documents}
    approved_rows = {
        str(item.get("document_id")): item
        for item in approved.get("documents") or []
        if isinstance(item, dict) and item.get("document_id")
    }
    if set(approved_rows) != set(by_id):
        blockers.append("document_set_mismatch")
    else:
        for document_id, row in approved_rows.items():
            document = by_id[document_id]
            if row.get("source_content_hash") != document.content_hash:
                blockers.append(f"content_hash_mismatch:{document_id}")
            if row.get("source_metadata_hash") != approved_plan_metadata_hash(document):
                blockers.append(f"metadata_hash_mismatch:{document_id}")

    stored = set(stored_ids)
    sensitive = _BLOCKING_CODES | _SENSITIVE_CODES
    for document in documents:
        if document.id not in stored:
            continue
        codes = [code for code in restricted_line_codes(_storage_surface(document)) if code in sensitive]
        if codes:
            blockers.append(f"sensitive_store_blocked:{document.id}:{','.join(codes)}")
    for relation in relations:
        if relation.source_id not in stored or relation.target_id not in stored:
            continue
        codes = [code for code in restricted_line_codes(relation.basis) if code in sensitive]
        if codes:
            blockers.append(
                f"sensitive_relation_blocked:{relation.relation_key}:{','.join(codes)}"
            )
    return blockers
