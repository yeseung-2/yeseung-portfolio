"""Deterministic migration dry run.

The planner never opens Neo4j and never requests embeddings. Legacy vectors
are reusable only when the embedding input, chunking strategy, model, and
revision metadata all match. A matching note id is not enough.
"""

from __future__ import annotations

from app.embedding import EMBEDDING_DIM, MODEL_ID
from app.knowledge.errors import MigrationApplyDisabled
from app.knowledge.models import (
    BackupManifest,
    ContentAlignment,
    DocumentClassification,
    DocumentRelation,
    KnowledgeDocument,
    MigrationPlan,
    MigrationReport,
    PlannedDocument,
    PlannedRelation,
    ProjectionNote,
    ProjectionSnapshot,
    VectorReuse,
)
from app.knowledge.publication import PublicationDecision, RelationDecision

_STRUCTURAL_EXCLUSION = frozenset(
    {
        "visibility_not_public",
        "private_document_type",
        "display_only_document_type",
        "retrieval_policy_display_only",
        "retrieval_excluded",
        "excluded_document_id",
        "sensitive_public_blocked",
        "contact_not_rag",
    }
)


def _alignment(document: KnowledgeDocument, note: ProjectionNote | None) -> ContentAlignment:
    if note is None:
        return "new"
    if not note.content_hash or not note.embedding_input_hash:
        return "not_compared"
    if note.content_hash != document.content_hash:
        return "content_changed"
    if note.embedding_input_hash != document.embedding_input_hash:
        return "embedding_input_changed"
    if note.metadata_hash and note.metadata_hash != document.metadata_hash:
        return "metadata_only"
    return "matching"


def _vector_reuse(
    document: KnowledgeDocument,
    note: ProjectionNote | None,
    *,
    expected_embedding_model: str,
    expected_embedding_revision: str | None,
    expected_chunking_strategy: str,
) -> tuple[VectorReuse, str]:
    if note is None:
        return "reembed_required", "not_in_projection"
    if note.chunk_count != 1 or expected_chunking_strategy != "structure":
        return "reembed_required", "chunking_strategy_unproven"
    if note.embedding_model != expected_embedding_model:
        return "reembed_required", "model_mismatch"
    if not note.embedding_revision:
        return "reembed_required", "revision_metadata_missing"
    if expected_embedding_revision is None:
        return "reembed_required", "current_revision_not_compared"
    if note.embedding_revision != expected_embedding_revision:
        return "reembed_required", "revision_mismatch"
    if note.embedding_dim not in (None, EMBEDDING_DIM):
        return "reembed_required", "dimension_mismatch"
    if note.embedding_input_hash != document.embedding_input_hash:
        return "reembed_required", "embedding_input_mismatch"
    if (
        note.chunk_embedding_input_hash
        and note.chunk_embedding_input_hash != document.embedding_input_hash
    ):
        return "reembed_required", "chunk_text_mismatch"
    if not note.chunk_embedding_input_hash:
        return "reembed_required", "chunk_text_unproven"
    if (
        note.stored_embedding_input_hash
        and note.stored_embedding_input_hash != document.embedding_input_hash
    ):
        return "reembed_required", "stored_embedding_hash_mismatch"
    return "eligible", "input_strategy_model_revision_match"


def _is_structural_exclusion(document: KnowledgeDocument, reasons: list[str]) -> bool:
    if document.visibility == "private":
        return True
    if document.type in {"private", "contact"}:
        return True
    if document.retrieval_policy in {"display_only", "excluded"}:
        return True
    if document.sensitive_public is True:
        return True
    return bool(reasons) and set(reasons).issubset(_STRUCTURAL_EXCLUSION)


def plan_migration(
    documents: list[KnowledgeDocument],
    relations: list[DocumentRelation],
    snapshot: ProjectionSnapshot,
    decisions: list[PublicationDecision],
    relation_decisions: list[RelationDecision] | None = None,
    *,
    unresolved_duplicate_ids: list[str] | None = None,
    expected_embedding_model: str = MODEL_ID,
    expected_embedding_revision: str | None = None,
    expected_chunking_strategy: str = "structure",
) -> MigrationPlan:
    by_decision = {item.document_id: item for item in decisions}
    by_note = {item.note_id: item for item in snapshot.notes}
    relation_errors = {item.relation_key: item.errors for item in (relation_decisions or [])}
    duplicates = set(unresolved_duplicate_ids or [])
    source_ids = {document.id for document in documents}

    planned_documents: list[PlannedDocument] = []
    reuse_eligible: list[str] = []
    reembed: list[str] = []
    policy_ids: list[str] = []

    for document_id in sorted(duplicates):
        note = by_note.get(document_id)
        planned_documents.append(
            PlannedDocument(
                document_id=document_id,
                classification="policy_violation",
                content_alignment="not_compared",
                in_projection=note is not None,
                policy_reasons=["duplicate_id"],
                vector_reuse="not_applicable",
                vector_reuse_reason="duplicate_id",
                legacy=bool(note and note.legacy),
                projection_action="retain_previous",
            )
        )
        policy_ids.append(document_id)

    for document in sorted(documents, key=lambda item: item.id):
        decision = by_decision.get(document.id)
        reasons = list(decision.errors) if decision else ["publication_decision_missing"]
        note = by_note.get(document.id)
        alignment = _alignment(document, note)
        rag_accepted = bool(decision and decision.rag_accepted)
        if not rag_accepted:
            classification: DocumentClassification = (
                "removed_or_excluded"
                if _is_structural_exclusion(document, reasons)
                else "policy_violation"
            )
            vector: VectorReuse = "not_applicable"
            vector_reason = "publication_blocked"
            if classification == "policy_violation":
                policy_ids.append(document.id)
        elif note is None:
            classification = "new"
            vector = "reembed_required"
            vector_reason = "not_in_projection"
        elif alignment == "not_compared":
            classification = "embedding_input_changed"
            vector = "reembed_required"
            vector_reason = "equivalence_unproven"
        else:
            classification = alignment
            vector, vector_reason = _vector_reuse(
                document,
                note,
                expected_embedding_model=expected_embedding_model,
                expected_embedding_revision=expected_embedding_revision,
                expected_chunking_strategy=expected_chunking_strategy,
            )
        if rag_accepted and vector == "eligible":
            reuse_eligible.append(document.id)
        elif rag_accepted and vector == "reembed_required":
            reembed.append(document.id)
        planned_documents.append(
            PlannedDocument(
                document_id=document.id,
                classification=classification,
                content_alignment=alignment,
                in_projection=note is not None,
                policy_reasons=reasons if not rag_accepted else [],
                vector_reuse=vector,
                vector_reuse_reason=vector_reason,
                legacy=bool(note.legacy) if note is not None else False,
                projection_action="retain_previous",
            )
        )

    known = source_ids | duplicates
    for note in sorted(snapshot.notes, key=lambda item: item.note_id):
        if note.note_id in known:
            continue
        planned_documents.append(
            PlannedDocument(
                document_id=note.note_id,
                classification="missing_source",
                content_alignment="not_compared",
                in_projection=True,
                policy_reasons=["missing_source_document"],
                vector_reuse="not_applicable",
                vector_reuse_reason="missing_source_document",
                legacy=note.legacy,
                projection_action="retain_previous",
            )
        )

    source_relations = {relation.relation_key: relation for relation in relations}
    projection_relations = {relation.relation_key: relation for relation in snapshot.relations}
    planned_relations: list[PlannedRelation] = []
    for key in sorted(set(source_relations) | set(projection_relations)):
        reasons = relation_errors.get(key, [])
        in_source = key in source_relations
        in_projection = key in projection_relations
        if in_source and not in_projection:
            planned_relations.append(
                PlannedRelation(relation_key=key, change="added", policy_reasons=reasons)
            )
            continue
        if in_projection and not in_source:
            planned_relations.append(
                PlannedRelation(relation_key=key, change="removed", policy_reasons=reasons)
            )
            continue
        if not in_source or not in_projection:
            continue
        source = source_relations[key]
        current = projection_relations[key]
        if source.status != current.status or source.basis_hash != current.basis_hash:
            planned_relations.append(
                PlannedRelation(relation_key=key, change="changed", policy_reasons=reasons)
            )

    planned_documents.sort(key=lambda item: (item.classification, item.document_id))
    return MigrationPlan(
        documents=planned_documents,
        relations=planned_relations,
        policy_violation_ids=sorted(set(policy_ids)),
        vector_reuse_eligible_ids=sorted(reuse_eligible),
        reembed_required_ids=sorted(reembed),
        writes_executed=0,
        apply_enabled=False,
    )


def apply_migration(
    plan: MigrationPlan,
    session=None,
    *,
    confirm_apply: bool = False,
    backup_manifest: BackupManifest | None = None,
) -> None:
    """Explicit apply entry point. Live writes stay disabled in this phase.

    A future apply must refuse to run unless an evaluation snapshot manifest
    is present. Calling this function does not modify Neo4j.
    """
    if plan.writes_executed != 0:
        raise MigrationApplyDisabled("plan_records_unexpected_writes")
    if not confirm_apply:
        raise MigrationApplyDisabled("migration_apply_disabled")
    if backup_manifest is None or backup_manifest.purpose != "evaluation_snapshot":
        raise MigrationApplyDisabled("evaluation_snapshot_required")
    if session is not None:
        raise MigrationApplyDisabled("live_migration_write_disabled")
    raise MigrationApplyDisabled("live_migration_write_disabled")


def build_migration_report(
    plan: MigrationPlan,
    *,
    exclusion_counts: dict[str, int] | None = None,
    unresolved_duplicate_ids: list[str] | None = None,
    unsupported_relation_types: list[str] | None = None,
    notes: list[str] | None = None,
) -> MigrationReport:
    classification_counts: dict[str, int] = {}
    for item in plan.documents:
        classification_counts[item.classification] = classification_counts.get(item.classification, 0) + 1
    relation_counts: dict[str, int] = {}
    for item in plan.relations:
        relation_counts[item.change] = relation_counts.get(item.change, 0) + 1
    return MigrationReport(
        plan=plan,
        exclusion_counts=dict(sorted((exclusion_counts or {}).items())),
        classification_counts=dict(sorted(classification_counts.items())),
        relation_change_counts=dict(sorted(relation_counts.items())),
        unresolved_duplicate_ids=sorted(unresolved_duplicate_ids or []),
        unsupported_relation_types=sorted(unsupported_relation_types or []),
        notes=list(notes or []),
        writes_executed=0,
        apply_enabled=False,
    )
