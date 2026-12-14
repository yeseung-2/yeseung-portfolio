"""Separate management relations from RAG retrieval relations.

Management retains every explicit vault relation, including types the RAG
allowlist does not search. Those types are not deleted and not renamed.
A relation enters the RAG graph only when its type is already allowed, its
status is reviewed, and both endpoints are approved for RAG.
"""

from __future__ import annotations

from app.ingestion.schema_allowlist import (
    ALLOWED_RELATION_TYPES,
    MANAGEMENT_ONLY_RELATION_TYPES,
)
from app.knowledge.models import DocumentRelation

Placement = str


def classify_stored_relation(
    relation: DocumentRelation,
    *,
    rag_endpoint_ids: set[str],
) -> tuple[Placement, list[str]]:
    reasons: list[str] = []
    if relation.relation_type in MANAGEMENT_ONLY_RELATION_TYPES:
        reasons.append("management_only_type")
        placement = "management_only"
    elif relation.relation_type in ALLOWED_RELATION_TYPES:
        placement = "rag_eligible"
    else:
        reasons.append("unknown_relation_type")
        placement = "management_only"

    if relation.status != "source_reviewed":
        reasons.append("relation_status_not_reviewed")
        placement = "management_only"
    if relation.source_id not in rag_endpoint_ids or relation.target_id not in rag_endpoint_ids:
        reasons.append("endpoint_not_publicly_eligible")
        placement = "management_only"
    return placement, reasons
