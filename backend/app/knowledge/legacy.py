"""Map existing vault approvals onto the knowledge model without promoting them.

Original YAML is not edited. ``publication_categories`` candidates come from
the note-type map and stay unconfirmed. ``third_party: anonymized`` is not
created. Legacy approval stays distinct from administrator publication approval.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.embedding import EMBEDDING_DIM, MODEL_ID
from app.ingestion.schema_allowlist import (
    MANAGEMENT_ONLY_RELATION_TYPES,
    NOTE_TYPE_TO_DEFAULT_PUBLICATION_CATEGORIES,
)
from app.knowledge.errors import MigrationApplyDisabled
from app.knowledge.hashing import embedding_input_hash, normalize_text, sha256_text
from app.knowledge.models import DocumentRelation, KnowledgeDocument, ProjectionNote
from app.knowledge.publication import evaluate_document
from app.knowledge.relations import classify_stored_relation
from app.knowledge.sanitizer import (
    restricted_line_codes,
    sanitize_retrieval_body,
    strip_linked_notes_section,
)

_SNAPSHOT_NAMES = frozenset(
    {
        "evaluation-snapshot.json",
        "evaluation-snapshot.manifest.json",
    }
)

_REASON_DECISION = {
    "publication_category_confirmation": "confirm_publication_categories",
    "third_party_anonymization_review": "attest_third_party_anonymization",
    "pii_removal_required": "approve_pii_removal",
    "display_only": "approve_display_publication",
    "review_pending": "complete_source_review",
    "private": "keep_private_exclude_cloud",
    "relation_verification": "verify_relations",
}

_BLOCKING_REASONS = frozenset({"private", "review_pending", "display_only"})


class LegacyDocumentRecord(BaseModel):
    """Sanitized review row. The Markdown body is not stored."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    document_type: str
    title: str
    visibility: str | None = None
    verified: bool | None = None
    review_status: str | None = None
    legacy_approval: str | None = None
    admin_publication_approval: str | None = None
    source_form: str = "missing"
    verification_scope_present: bool = False
    retrieval_policy: str | None = None
    sensitive_public: bool | None = None
    related: list[str] = Field(default_factory=list)
    publication_category_candidates: list[str] = Field(default_factory=list)
    publication_categories_confirmed: bool = False
    third_party: str | None = None
    review_reasons: list[str] = Field(default_factory=list)
    required_decisions: list[str] = Field(default_factory=list)
    manual_review: bool = True
    retrieval_transform: str = "unchanged"
    restricted_pattern_codes: list[str] = Field(default_factory=list)


class LegacyRelationRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relation_key: str
    source_id: str
    target_id: str
    relation_type: str
    status: str
    basis_hash: str
    placement: str
    reasons: list[str] = Field(default_factory=list)


class VectorReuseAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    disposition: str
    reasons: list[str] = Field(default_factory=list)


class ReviewSelection(BaseModel):
    """Decisions a reviewer explicitly accepted for one document."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    accepted_decisions: list[str] = Field(default_factory=list)


class ApprovedMigrationManifest(BaseModel):
    """Approved manifest required before an offline apply.

    There is no bulk-approval field. Unknown keys, including an approve-all
    flag, are rejected.
    """

    model_config = ConfigDict(extra="forbid")

    source_fingerprint: str
    projection_fingerprint: str
    selections: list[ReviewSelection] = Field(default_factory=list)


def candidate_publication_categories(document_type: str) -> list[str]:
    return sorted(NOTE_TYPE_TO_DEFAULT_PUBLICATION_CATEGORIES.get(document_type, ()))


def _pending(document: KnowledgeDocument) -> bool:
    if document.verified is not True:
        return True
    if document.review_status != "source_reviewed":
        return True
    if document.approval in {None, "", "not_approved", "pending"}:
        return True
    return False


def _private(document: KnowledgeDocument) -> bool:
    return (
        document.visibility == "private"
        or document.type == "private"
        or document.retrieval_policy == "excluded"
    )


def _display_only(document: KnowledgeDocument) -> bool:
    return document.type == "contact" or document.retrieval_policy == "display_only"


def relation_review_ids(
    documents: list[KnowledgeDocument],
    relations: list[DocumentRelation],
) -> set[str]:
    """Documents incident to a relation that still needs a human check."""
    by_id = {document.id: document for document in documents}
    flagged: set[str] = set()
    for relation in relations:
        structural = relation.relation_type in MANAGEMENT_ONLY_RELATION_TYPES
        structural = structural or relation.status != "source_reviewed"
        endpoints = (relation.source_id, relation.target_id)
        for endpoint in endpoints:
            other_id = relation.target_id if endpoint == relation.source_id else relation.source_id
            other = by_id.get(other_id)
            if other is None or _private(other) or _display_only(other) or _pending(other):
                structural = True
        if structural:
            flagged.update(endpoints)
    return {item for item in flagged if item in by_id}


def adapt_document(
    document: KnowledgeDocument,
    policy: dict,
    *,
    relation_ids: set[str],
) -> LegacyDocumentRecord:
    """Build a review record. Does not change ``document`` or its approval."""
    retrieval_body = strip_linked_notes_section(document.body)
    codes = restricted_line_codes(retrieval_body)
    reasons: list[str] = []
    if _private(document):
        reasons.append("private")
    if _display_only(document):
        reasons.append("display_only")
    if _pending(document):
        reasons.append("review_pending")
    open_for_publication = not set(reasons) & _BLOCKING_REASONS
    if open_for_publication and not document.publication_categories:
        reasons.append("publication_category_confirmation")
    if (
        open_for_publication
        and policy.get("third_party_handling") == "anonymized_only"
        and document.third_party != "anonymized"
    ):
        reasons.append("third_party_anonymization_review")
    if document.id in relation_ids:
        reasons.append("relation_verification")
    if codes:
        reasons.append("pii_removal_required")
    decision = evaluate_document(document, policy)
    if decision.rag_accepted and "pii_removal_required" not in reasons:
        reasons.append("legacy_approval_and_new_policy_met")
    decisions = [_REASON_DECISION[reason] for reason in reasons if reason in _REASON_DECISION]
    transform = (
        "linked_notes_section_removed"
        if retrieval_body != normalize_text(document.body)
        else "unchanged"
    )
    return LegacyDocumentRecord(
        document_id=document.id,
        document_type=document.type,
        title=document.title,
        visibility=document.visibility,
        verified=document.verified,
        review_status=document.review_status,
        legacy_approval=document.approval,
        admin_publication_approval=None,
        source_form=document.source_form,
        verification_scope_present=bool((document.verification_scope or "").strip()),
        retrieval_policy=document.retrieval_policy,
        sensitive_public=document.sensitive_public,
        related=list(document.related),
        publication_category_candidates=candidate_publication_categories(document.type),
        publication_categories_confirmed=False,
        third_party=None,
        review_reasons=reasons,
        required_decisions=decisions,
        manual_review=bool(decisions),
        retrieval_transform=transform,
        restricted_pattern_codes=codes,
    )


def adapt_relations(
    relations: list[DocumentRelation],
    *,
    rag_endpoint_ids: set[str],
) -> list[LegacyRelationRecord]:
    records: list[LegacyRelationRecord] = []
    for relation in relations:
        placement, reasons = classify_stored_relation(
            relation, rag_endpoint_ids=rag_endpoint_ids
        )
        records.append(
            LegacyRelationRecord(
                relation_key=relation.relation_key,
                source_id=relation.source_id,
                target_id=relation.target_id,
                relation_type=relation.relation_type,
                status=relation.status,
                basis_hash=relation.basis_hash,
                placement=placement,
                reasons=reasons,
            )
        )
    records.sort(key=lambda item: item.relation_key)
    return records


def review_corpus(
    documents: list[KnowledgeDocument],
    relations: list[DocumentRelation],
    policy: dict,
) -> tuple[list[LegacyDocumentRecord], list[LegacyRelationRecord]]:
    flagged = relation_review_ids(documents, relations)
    rows = [adapt_document(document, policy, relation_ids=flagged) for document in documents]
    rows.sort(key=lambda item: item.document_id)
    accepted = {
        document.id
        for document in documents
        if evaluate_document(document, policy).rag_accepted
    }
    return rows, adapt_relations(relations, rag_endpoint_ids=accepted)


def selection_covers(record: LegacyDocumentRecord, selection: ReviewSelection | None) -> bool:
    if selection is None or selection.document_id != record.document_id:
        return False
    return set(record.required_decisions).issubset(selection.accepted_decisions)


def rag_publishable(record: LegacyDocumentRecord, selection: ReviewSelection | None) -> bool:
    """True only when a reviewer accepted every decision and the row is not blocked.

    Pending, private, and display-only rows stay unpublished. Selecting their
    decision does not promote them.
    """
    if set(record.review_reasons) & _BLOCKING_REASONS:
        return False
    if "legacy_approval_and_new_policy_met" in record.review_reasons and not record.required_decisions:
        return True
    return selection_covers(record, selection)


def display_publishable(record: LegacyDocumentRecord, selection: ReviewSelection | None) -> bool:
    if "display_only" not in record.review_reasons:
        return False
    if "private" in record.review_reasons or "review_pending" in record.review_reasons:
        return False
    if selection is None:
        return False
    return "approve_display_publication" in selection.accepted_decisions


def source_fingerprint(
    documents: list[KnowledgeDocument],
    relations: list[DocumentRelation],
) -> str:
    payload = {
        "documents": [
            {
                "id": document.id,
                "content_hash": document.content_hash,
                "metadata_hash": document.metadata_hash,
            }
            for document in sorted(documents, key=lambda item: item.id)
        ],
        "relations": [
            {
                "relation_key": relation.relation_key,
                "status": relation.status,
                "basis_hash": relation.basis_hash,
            }
            for relation in sorted(relations, key=lambda item: item.relation_key)
        ],
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256_text("legacy-source-v1\n" + encoded)


def projection_fingerprint(notes: list[ProjectionNote]) -> str:
    payload = [
        {
            "id": note.note_id,
            "embedding_input_hash": note.embedding_input_hash,
            "chunk_embedding_input_hash": note.chunk_embedding_input_hash,
            "chunk_count": note.chunk_count,
            "embedding_model": note.embedding_model,
            "embedding_revision": note.embedding_revision,
            "embedding_dim": note.embedding_dim,
        }
        for note in sorted(notes, key=lambda item: item.note_id)
    ]
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256_text("legacy-projection-v1\n" + encoded)


def assert_manifest_destination(path: Path) -> None:
    if path.name in _SNAPSHOT_NAMES or "evaluation-snapshot" in path.name:
        raise MigrationApplyDisabled("evaluation_snapshot_overwrite_refused")


def write_legacy_manifest(path: Path, payload: dict[str, Any]) -> None:
    from app.knowledge.filesec import write_private_text

    assert_manifest_destination(path)
    write_private_text(path, json.dumps(payload, ensure_ascii=False, indent=2))


def assess_vector_reuse(
    documents: list[KnowledgeDocument],
    rag_notes: list[dict[str, Any]],
    projection: list[ProjectionNote],
    *,
    chunking_strategy: str = "structure",
    expected_weight_revision: str | None = None,
) -> list[VectorReuseAssessment]:
    """Compare production retrieval input with the existing embedding input.

    A raw vault-body hash difference is not itself a re-embed decision.
    Definitive reuse also requires a weight revision distinct from the model id.
    The embedding model is not loaded.
    """
    rag_by_id = {str(item.get("id")): item for item in rag_notes if item.get("id")}
    projection_by_id = {note.note_id: note for note in projection}
    results: list[VectorReuseAssessment] = []
    for document in sorted(documents, key=lambda item: item.id):
        reasons: list[str] = []
        stripped = strip_linked_notes_section(document.body)
        sanitized, removed = sanitize_retrieval_body(document.body)
        if stripped != normalize_text(document.body):
            reasons.append("linked_notes_section_removed")
        rag = rag_by_id.get(document.id)
        note = projection_by_id.get(document.id)
        if _private(document) or _display_only(document):
            results.append(
                VectorReuseAssessment(
                    document_id=document.id,
                    disposition="not_applicable",
                    reasons=reasons + ["excluded_from_rag"],
                )
            )
            continue
        if rag is None or note is None:
            results.append(
                VectorReuseAssessment(
                    document_id=document.id,
                    disposition="not_applicable",
                    reasons=reasons + ["not_in_projection"],
                )
            )
            continue
        rag_text = normalize_text(str(rag.get("text") or ""))
        if stripped != rag_text:
            reasons.append("retrieval_body_mismatch")
        if removed or sanitized != stripped:
            reasons.append("pii_removal_changes_embedding_input")
        production_hash = embedding_input_hash(document.title, sanitized)
        rag_hash = embedding_input_hash(str(rag.get("title") or document.title), rag_text)
        input_matches = (
            production_hash == rag_hash
            and note.embedding_input_hash == rag_hash
            and note.chunk_embedding_input_hash == rag_hash
        )
        if input_matches:
            reasons.append("embedding_input_matches")
        else:
            reasons.append("embedding_input_mismatch")
        strategy_ok = note.chunk_count == 1 and chunking_strategy == "structure"
        if strategy_ok:
            reasons.append("chunking_strategy_structure")
        else:
            reasons.append("chunking_strategy_mismatch")
        if note.embedding_model == MODEL_ID:
            reasons.append("embedding_model_matches")
        else:
            reasons.append("embedding_model_mismatch")
        if note.embedding_dim == EMBEDDING_DIM:
            reasons.append("embedding_dimension_matches")
        else:
            reasons.append("embedding_dimension_mismatch")
        revision = note.embedding_revision
        revision_insufficient = not revision or revision == MODEL_ID or revision == note.embedding_model
        if expected_weight_revision and revision == expected_weight_revision and not revision_insufficient:
            reasons.append("revision_metadata_matches")
        elif revision_insufficient:
            reasons.append("revision_metadata_insufficient")
        else:
            reasons.append("revision_metadata_mismatch")
        definitive = {
            "embedding_input_matches",
            "chunking_strategy_structure",
            "embedding_model_matches",
            "embedding_dimension_matches",
            "revision_metadata_matches",
        }.issubset(reasons) and "pii_removal_changes_embedding_input" not in reasons
        possible = {
            "embedding_input_matches",
            "chunking_strategy_structure",
            "embedding_model_matches",
            "embedding_dimension_matches",
            "revision_metadata_insufficient",
        }.issubset(reasons) and "pii_removal_changes_embedding_input" not in reasons
        if definitive:
            disposition = "definitive_reuse"
        elif possible:
            disposition = "possible_reuse"
        else:
            disposition = "reembed"
        results.append(
            VectorReuseAssessment(
                document_id=document.id,
                disposition=disposition,
                reasons=reasons,
            )
        )
    return results


def summarize_review(
    records: list[LegacyDocumentRecord],
    relations: list[LegacyRelationRecord],
    reuse: list[VectorReuseAssessment],
) -> dict[str, Any]:
    reason_counts: dict[str, int] = {}
    for record in records:
        for reason in record.review_reasons:
            reason_counts[reason] = reason_counts.get(reason, 0) + 1
    manual = [
        {
            "document_id": record.document_id,
            "document_type": record.document_type,
            "review_reasons": record.review_reasons,
            "required_decisions": record.required_decisions,
        }
        for record in records
        if record.manual_review
    ]
    placement_counts: dict[str, int] = {}
    relation_type_counts: dict[str, int] = {}
    for relation in relations:
        placement_counts[relation.placement] = placement_counts.get(relation.placement, 0) + 1
        relation_type_counts[relation.relation_type] = (
            relation_type_counts.get(relation.relation_type, 0) + 1
        )
    reuse_counts: dict[str, int] = {}
    for item in reuse:
        reuse_counts[item.disposition] = reuse_counts.get(item.disposition, 0) + 1
    multi = sum(1 for record in records if len(record.review_reasons) > 1)
    return {
        "unique_documents": len(records),
        "reason_membership_total": sum(reason_counts.values()),
        "documents_with_multiple_reasons": multi,
        "reason_counts": dict(sorted(reason_counts.items())),
        "manual_review_count": len(manual),
        "manual_review": manual,
        "relation_count": len(relations),
        "placement_counts": dict(sorted(placement_counts.items())),
        "relation_type_counts": dict(sorted(relation_type_counts.items())),
        "management_only_type_count": sum(
            1 for relation in relations if "management_only_type" in relation.reasons
        ),
        "reuse_counts": dict(sorted(reuse_counts.items())),
        "reuse": [item.model_dump() for item in reuse],
    }
