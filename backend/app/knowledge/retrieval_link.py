"""Compare one source document with its existing retrieval note.

Linking is per document. It needs an explicitly approved document and the full
confirmation checklist. Ownership and publication are separate: a linked note
stays out of operational search until its document is published.
This module does not write Neo4j and does not publish the document.
"""

from __future__ import annotations

from app.embedding import MODEL_ID
from app.ingestion.schema_allowlist import ALLOWED_RELATION_TYPES
from app.knowledge.hashing import hash_precomposed_embedding_input
from app.knowledge.models import DocumentRelation, KnowledgeDocument
from app.knowledge.operational_embedding import EXPECTED_REVISION
from app.knowledge.publication import evaluate_document
from app.knowledge.sanitizer import restricted_line_codes, retrieval_text_hash

REQUIRED_LINK_CHECKS = frozenset(
    {
        "source_id",
        "retrieval_transform",
        "existing_note",
        "existing_chunk",
        "relations",
        "approval_record",
    }
)
# Reported for the administrator. These do not refuse the link.
INFORMATIONAL_REASONS = frozenset({"embedding_revision_unconfirmed", "content_changed_since_transfer"})
NEVER_LINKED_IDS = frozenset({"PRO-001"})


def approval_errors(
    document: KnowledgeDocument, disposition: str | None, policy: dict | None
) -> list[str]:
    """Reasons this document is not explicitly approved for publication."""
    if not policy or not policy.get("approved_categories"):
        return ["publication_policy_missing"]
    errors = [] if disposition == "approve" else ["disposition_not_approved"]
    decision = evaluate_document(document, policy)
    if not decision.rag_accepted:
        errors.extend(decision.errors)
    return errors


def assess_retrieval_link(
    *,
    document: KnowledgeDocument,
    disposition: str | None,
    policy: dict | None,
    snapshots: list[dict],
    note_present: bool,
    chunks: list[dict],
    legacy_relations: list[tuple[str, str, str]],
    draft_relations: list[DocumentRelation],
    source_ids: set[str],
    note_ids: set[str],
    managed: bool,
) -> dict[str, object]:
    """Return per-check results for this one document.

    ``reuse_embedding`` is true only when the stored model revision is the
    local weight commit and the stored text is the current retrieval text.
    Otherwise the caller re-embeds that document with BGE-M3. Text that only
    matches an earlier stored revision still proves which document the note
    came from, so a later web edit does not block the link.

    Relations are compared where both endpoints exist as a source document and
    as a retrieval note. Edges to an excluded document (PRO-001) are counted
    and are not adopted.
    """

    reasons: list[str] = []
    current_hash = retrieval_text_hash(document.title, document.body)
    chunk = chunks[0] if len(chunks) == 1 else None
    stored_text = "" if chunk is None else str(chunk.get("text") or "")
    stored_hash = hash_precomposed_embedding_input(stored_text) if stored_text else ""

    ids_ok = document.id not in NEVER_LINKED_IDS and all(
        str(item.get("note_id") or "") == document.id for item in chunks
    )
    if not ids_ok:
        reasons.append("source_id_mismatch")
    if not note_present:
        reasons.append("existing_note_missing")
    if chunk is None:
        reasons.append("chunk_count_mismatch")

    text_matches = bool(stored_hash) and stored_hash == current_hash
    known_hashes = {
        retrieval_text_hash(str(item.get("title") or ""), str(item.get("body") or ""))
        for item in snapshots
    }
    transform_ok = text_matches or (bool(stored_hash) and stored_hash in known_hashes)
    if chunk is not None and not transform_ok:
        reasons.append("retrieval_transform_mismatch")
    if transform_ok and not text_matches:
        reasons.append("content_changed_since_transfer")

    sensitive = restricted_line_codes(
        "\n".join([document.title, document.body, *document.source, stored_text])
    )
    if sensitive:
        reasons.append("sensitive_content_blocked")

    comparable = (source_ids & note_ids) - NEVER_LINKED_IDS
    expected = {
        (relation.source_id, relation.relation_type, relation.target_id)
        for relation in draft_relations
        if document.id in {relation.source_id, relation.target_id}
        and relation.relation_type in ALLOWED_RELATION_TYPES
        and relation.status == "source_reviewed"
        and {relation.source_id, relation.target_id} <= comparable
    }
    touching = {item for item in legacy_relations if document.id in {item[0], item[2]}}
    existing = {item for item in touching if {item[0], item[2]} <= comparable}
    relations_ok = expected == existing
    if not relations_ok:
        reasons.append("relation_mismatch")

    approval = approval_errors(document, disposition, policy)
    if approval:
        reasons.append("publication_not_approved")

    revision_ok = (
        chunk is not None
        and chunk.get("embedding_model") == MODEL_ID
        and chunk.get("embedding_revision") == EXPECTED_REVISION
        and bool(chunk.get("embedding"))
    )
    if chunk is not None and not revision_ok:
        reasons.append("embedding_revision_unconfirmed")

    ok = not [reason for reason in reasons if reason not in INFORMATIONAL_REASONS]
    return {
        "ok": ok,
        "already_managed": managed,
        "reuse_embedding": ok and revision_ok and text_matches,
        "reasons": reasons,
        "approval_errors": approval,
        "checks": {
            "source_id": ids_ok,
            "retrieval_transform": transform_ok and not sensitive,
            "existing_note": note_present,
            "existing_chunk": chunk is not None,
            "relations": relations_ok,
            "approval_record": not approval,
        },
        "relations": {
            "matched": len(expected & existing),
            "missing_in_retrieval": sorted("|".join(item) for item in expected - existing),
            "missing_in_source": sorted("|".join(item) for item in existing - expected),
            "not_adopted": len(touching - existing),
        },
        "embedding_input_hash": current_hash,
    }
