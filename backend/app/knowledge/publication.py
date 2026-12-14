"""Publication gate for administrator writes.

The evaluated ingestion path (``validate_document``) is unchanged: it still
warns and omits notes. This gate is the production behavior. It returns
explicit errors and does not drop a document quietly. A rejected decision
does not replace an existing published revision.

Visibility is not approval. Missing publication categories, missing
third-party attestation, and a missing policy file fail closed.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from app.ingestion.pii import scan_restricted_knowledge_text
from app.ingestion.publication_policy import PublicationPolicyError, load_publication_policy
from app.ingestion.schema_allowlist import (
    ALLOWED_NOTE_TYPES,
    ALLOWED_RELATION_TYPES,
    RAG_FORBIDDEN_PUBLICATION_CATEGORIES,
)
from app.knowledge.errors import MigrationApplyDisabled
from app.knowledge.models import (
    DocumentRelation,
    DocumentRevision,
    KnowledgeDocument,
    PublicationDecision,
)

_PATTERN_CATEGORY = {
    "email_pattern": "이메일",
    "phone_pattern": "휴대전화 번호",
    "date_of_birth": "생년월일 및 나이",
}

_DISPLAY_ONLY_TYPES = frozenset({"contact"})


class RelationDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relation_key: str
    accepted: bool = False
    errors: list[str] = Field(default_factory=list)


class PublicationBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    decisions: list[PublicationDecision] = Field(default_factory=list)
    relations: list[RelationDecision] = Field(default_factory=list)
    policy_error: str | None = None


def load_strict_publication_policy(policy_path: str | Path | None) -> dict:
    """Fail when the policy file or approved categories are absent."""
    if policy_path is None:
        raise PublicationPolicyError("publication_policy_missing")
    path = Path(policy_path)
    if not path.is_file():
        raise PublicationPolicyError("publication_policy_not_found")
    policy = load_publication_policy(str(path))
    categories = policy.get("approved_categories")
    if not categories:
        raise PublicationPolicyError("approved_categories_not_configured")
    return policy


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _pattern_codes(document: KnowledgeDocument) -> list[str]:
    codes: list[str] = []
    for field_name, text in (("title", document.title), ("body", document.body)):
        for finding in scan_restricted_knowledge_text(
            text, context=f"note:{document.id}:{field_name}"
        ):
            codes.append(finding.rsplit(":", 1)[-1])
    return _unique(codes)


def _approval_errors(document: KnowledgeDocument, policy: dict) -> list[str]:
    errors: list[str] = []
    approved_date = policy.get("approved_date")
    if not document.approval:
        errors.append("approval_missing")
    elif document.approval in {"not_approved", "pending"}:
        errors.append("not_approved")
    elif approved_date and document.approval != f"approved_{approved_date}":
        errors.append("approval_not_explicit")
    return errors


def _category_errors(document: KnowledgeDocument, policy: dict) -> list[str]:
    errors: list[str] = []
    if not document.publication_categories:
        errors.append("publication_categories_missing")
        return errors
    approved = set(policy.get("approved_categories") or [])
    unknown = [item for item in document.publication_categories if item not in approved]
    if unknown:
        errors.append("category_not_approved")
    for category in document.publication_categories:
        if category in RAG_FORBIDDEN_PUBLICATION_CATEGORIES:
            errors.append(f"rag_forbidden_category:{category}")
    return errors


def _pattern_blocks_display(code: str, document: KnowledgeDocument) -> bool:
    if code in {"resident_registration_number", "credential_pattern", "bearer_pattern"}:
        return True
    category = _PATTERN_CATEGORY.get(code)
    if category is None:
        return True
    return category not in document.publication_categories


def evaluate_document(document: KnowledgeDocument, policy: dict) -> PublicationDecision:
    errors: list[str] = []
    excluded = set(policy.get("blocked_note_ids") or []) | set(
        policy.get("rag_exclude_note_ids") or []
    )
    if document.id in excluded:
        errors.append("excluded_document_id")
    if document.visibility != "public":
        errors.append("visibility_not_public")
    if document.verified is not True:
        errors.append("not_verified")
    if document.review_status != "source_reviewed":
        errors.append("review_status_not_source_reviewed")
    errors.extend(_approval_errors(document, policy))
    if document.retrieval_policy is None:
        errors.append("retrieval_policy_missing")
    elif document.retrieval_policy not in {"rag", "excluded", "display_only"}:
        errors.append("retrieval_policy_unsupported")
    if document.sensitive_public is True:
        errors.append("sensitive_public_blocked")
    if not (document.verification_scope or "").strip():
        errors.append("verification_scope_missing")
    if not document.source:
        errors.append("source_missing")
    errors.extend(_category_errors(document, policy))
    if policy.get("third_party_handling") == "anonymized_only" and document.third_party != "anonymized":
        errors.append("third_party_attestation_missing")
    if document.type not in ALLOWED_NOTE_TYPES:
        if document.type in _DISPLAY_ONLY_TYPES:
            errors.append("display_only_document_type")
        elif document.type == "private":
            errors.append("private_document_type")
        else:
            errors.append("unsupported_document_type")
    if document.retrieval_policy == "excluded":
        errors.append("retrieval_excluded")
    if document.retrieval_policy == "display_only":
        errors.append("retrieval_policy_display_only")
    if document.type == "contact" and document.retrieval_policy == "rag":
        errors.append("contact_not_rag")
    for code in _pattern_codes(document):
        errors.append(f"restricted_pattern:{code}")

    errors = _unique(errors)
    rag_accepted = (
        document.retrieval_policy == "rag"
        and document.type in ALLOWED_NOTE_TYPES
        and not errors
    )
    display_errors = [
        item
        for item in errors
        if item not in {"retrieval_policy_display_only", "display_only_document_type"}
        and not item.startswith("rag_forbidden_category:")
        and not (
            item.startswith("restricted_pattern:")
            and not _pattern_blocks_display(item.split(":", 1)[1], document)
        )
    ]
    display_only_accepted = (
        document.retrieval_policy == "display_only"
        and document.type != "private"
        and not display_errors
    )
    display_accepted = rag_accepted or display_only_accepted
    return PublicationDecision(
        document_id=document.id,
        rag_accepted=rag_accepted,
        display_accepted=display_accepted,
        errors=errors,
        mutates_published_version=False,
    )


def evaluate_relations(
    relations: list[DocumentRelation],
    documents: list[KnowledgeDocument],
    decisions: list[PublicationDecision],
) -> list[RelationDecision]:
    known_ids = {document.id for document in documents}
    rag_ids = {decision.document_id for decision in decisions if decision.rag_accepted}
    seen: set[str] = set()
    results: list[RelationDecision] = []
    for relation in relations:
        errors: list[str] = []
        key = relation.relation_key
        if key in seen:
            errors.append("duplicate_relation")
        seen.add(key)
        if relation.relation_type not in ALLOWED_RELATION_TYPES:
            errors.append("unsupported_relation_type")
        if relation.source_id not in known_ids or relation.target_id not in known_ids:
            errors.append("missing_relation_target")
        elif relation.source_id not in rag_ids or relation.target_id not in rag_ids:
            errors.append("relation_endpoint_not_eligible")
        if relation.status != "source_reviewed":
            errors.append("relation_status_not_reviewed")
        results.append(
            RelationDecision(
                relation_key=key,
                accepted=not errors,
                errors=_unique(errors),
            )
        )
    return results


def evaluate_publication(
    documents: list[KnowledgeDocument],
    relations: list[DocumentRelation],
    policy: dict | None,
) -> PublicationBatch:
    if policy is None or not policy.get("approved_categories"):
        return PublicationBatch(
            ok=False,
            policy_error="publication_policy_missing",
        )
    decisions = [evaluate_document(document, policy) for document in documents]
    relation_decisions = evaluate_relations(relations, documents, decisions)
    ok = not any(decision.errors for decision in decisions) and all(
        item.accepted for item in relation_decisions
    )
    return PublicationBatch(ok=ok, decisions=decisions, relations=relation_decisions)


def apply_publication(
    decision: PublicationDecision,
    revisions: list[DocumentRevision],
    *,
    confirm_apply: bool = False,
) -> list[DocumentRevision]:
    """Keep the previous published revisions when the decision is rejected.

    Accepted decisions still do not write during this phase.
    """
    if not decision.rag_accepted and not decision.display_accepted:
        return list(revisions)
    if not confirm_apply:
        raise MigrationApplyDisabled("publication_apply_disabled")
    raise MigrationApplyDisabled("live_publication_write_disabled")
