"""Local review catalog, progress, and approved manifest.

Document bodies are served from the vault on request. Progress and manifests
store decisions only. Private and unsanitized sensitive text is not copied
into those files.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.knowledge.embedding_revision import initial_embedding_plan
from app.knowledge.errors import MigrationApplyDisabled
from app.knowledge.filesec import write_private_text
from app.knowledge.importer import import_vault
from app.knowledge.legacy import (
    ApprovedMigrationManifest,
    LegacyDocumentRecord,
    ReviewSelection,
    assert_manifest_destination,
    display_publishable,
    projection_fingerprint,
    rag_publishable,
    review_corpus,
    source_fingerprint,
)
from app.knowledge.models import DocumentRelation, KnowledgeDocument
from app.knowledge.publication import evaluate_document, load_strict_publication_policy
from app.knowledge.sanitizer import sanitize_retrieval_body

_ADDITIONAL = (
    "publication_category_confirmation",
    "third_party_anonymization_review",
    "pii_removal_required",
    "relation_verification",
)
_BLOCKED = frozenset({"private", "review_pending", "display_only"})


class ReviewProgressEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    disposition: str
    accepted_decisions: list[str] = Field(default_factory=list)


class ReviewCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    documents: list[KnowledgeDocument]
    relations: list[DocumentRelation]
    records: list[LegacyDocumentRecord]
    policy: dict[str, Any]
    source_fingerprint: str


def load_catalog(vault: Path, policy_path: Path) -> ReviewCatalog:
    imported = import_vault(vault)
    policy = load_strict_publication_policy(policy_path)
    records, _relation_records = review_corpus(imported.documents, imported.relations, policy)
    return ReviewCatalog(
        documents=imported.documents,
        relations=imported.relations,
        records=records,
        policy=policy,
        source_fingerprint=source_fingerprint(imported.documents, imported.relations),
    )


def load_progress(path: Path) -> dict[str, ReviewProgressEntry]:
    if not path.is_file():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    entries = payload.get("entries") or {}
    return {
        document_id: ReviewProgressEntry.model_validate(value)
        for document_id, value in entries.items()
    }


def save_progress(path: Path, entries: dict[str, ReviewProgressEntry]) -> None:
    assert_manifest_destination(path)
    write_private_text(
        path,
        json.dumps(
            {"entries": {key: value.model_dump() for key, value in sorted(entries.items())}},
            ensure_ascii=False,
            indent=2,
        ),
    )


def _blocked(record: LegacyDocumentRecord) -> bool:
    return bool(set(record.review_reasons) & _BLOCKED)


def additional_checks(record: LegacyDocumentRecord) -> list[str]:
    if _blocked(record):
        return []
    return [reason for reason in _ADDITIONAL if reason in record.review_reasons]


def list_rows(
    catalog: ReviewCatalog,
    progress: dict[str, ReviewProgressEntry],
    *,
    review_filter: str = "all",
    document_type: str | None = None,
) -> list[dict[str, Any]]:
    rows = []
    for record in catalog.records:
        entry = progress.get(record.document_id)
        disposition = entry.disposition if entry else None
        if document_type and record.document_type != document_type:
            continue
        if review_filter == "unreviewed" and disposition is not None:
            continue
        if review_filter == "reviewed" and disposition is None:
            continue
        if review_filter == "pii" and "pii_removal_required" not in record.review_reasons:
            continue
        if review_filter == "relations" and "relation_verification" not in record.review_reasons:
            continue
        if review_filter == "held" and disposition not in {"hold", "exclude"} and not _blocked(record):
            continue
        rows.append(
            {
                "document_id": record.document_id,
                "title": record.title,
                "document_type": record.document_type,
                "legacy_approval": record.legacy_approval,
                "review_status": record.review_status,
                "review_reasons": record.review_reasons,
                "required_decisions": record.required_decisions,
                "additional_checks": additional_checks(record),
                "restricted_pattern_codes": record.restricted_pattern_codes,
                "disposition": disposition,
                "publication_ready": disposition == "approve",
            }
        )
    return rows


def _record(catalog: ReviewCatalog, document_id: str) -> LegacyDocumentRecord:
    for record in catalog.records:
        if record.document_id == document_id:
            return record
    raise KeyError(document_id)


def _document(catalog: ReviewCatalog, document_id: str) -> KnowledgeDocument:
    for document in catalog.documents:
        if document.id == document_id:
            return document
    raise KeyError(document_id)


def detail(
    catalog: ReviewCatalog,
    progress: dict[str, ReviewProgressEntry],
    document_id: str,
) -> dict[str, Any]:
    record = _record(catalog, document_id)
    document = _document(catalog, document_id)
    decision = evaluate_document(document, catalog.policy)
    withheld = None
    review_body = None
    if "private" in record.review_reasons:
        withheld = "cloud_excluded"
    elif "display_only" in record.review_reasons and record.restricted_pattern_codes:
        withheld = "display_sensitive"
    elif record.restricted_pattern_codes:
        review_body, _codes = sanitize_retrieval_body(document.body)
    else:
        review_body = document.body
    relations = []
    for relation in catalog.relations:
        if relation.source_id != document_id and relation.target_id != document_id:
            continue
        relations.append(
            {
                "relation_type": relation.relation_type,
                "source_id": relation.source_id,
                "target_id": relation.target_id,
                "status": relation.status,
                "basis": None if withheld else relation.basis,
                "basis_withheld": withheld is not None,
            }
        )
    entry = progress.get(document_id)
    return {
        "document_id": record.document_id,
        "title": record.title,
        "document_type": record.document_type,
        "legacy_approval": record.legacy_approval,
        "admin_publication_approval": None,
        "review_status": record.review_status,
        "review_body": review_body,
        "body_withheld": withheld,
        "cleanup_before": document.body if withheld != "cloud_excluded" and record.restricted_pattern_codes else None,
        "cleanup_after": (
            sanitize_retrieval_body(document.body)[0]
            if withheld != "cloud_excluded" and record.restricted_pattern_codes
            else None
        ),
        "publication_category_candidates": record.publication_category_candidates,
        "publication_categories_confirmed": False,
        "restricted_pattern_codes": record.restricted_pattern_codes,
        "regex_is_not_complete": True,
        "third_party": None,
        "third_party_review_required": "third_party_anonymization_review" in record.review_reasons,
        "relations": relations,
        "rag_eligible": decision.rag_accepted,
        "additional_checks": additional_checks(record),
        "required_decisions": record.required_decisions,
        "review_reasons": record.review_reasons,
        "disposition": entry.disposition if entry else None,
        "accepted_decisions": entry.accepted_decisions if entry else [],
    }


def save_decision(
    catalog: ReviewCatalog,
    progress: dict[str, ReviewProgressEntry],
    document_id: str,
    *,
    disposition: str,
    accepted_decisions: list[str],
) -> ReviewProgressEntry:
    record = _record(catalog, document_id)
    if disposition not in {"approve", "hold", "exclude"}:
        raise MigrationApplyDisabled("disposition_rejected")
    unknown = [item for item in accepted_decisions if item not in record.required_decisions]
    if unknown:
        raise MigrationApplyDisabled("unknown_decision")
    if disposition != "approve":
        entry = ReviewProgressEntry(document_id=document_id, disposition=disposition, accepted_decisions=[])
        progress[document_id] = entry
        return entry
    if _blocked(record) and "display_only" not in record.review_reasons:
        raise MigrationApplyDisabled("review_promotion_blocked")
    if set(record.required_decisions) - set(accepted_decisions):
        raise MigrationApplyDisabled("review_incomplete")
    selection = ReviewSelection(document_id=document_id, accepted_decisions=list(accepted_decisions))
    if not rag_publishable(record, selection) and not display_publishable(record, selection):
        raise MigrationApplyDisabled("review_promotion_blocked")
    entry = ReviewProgressEntry(
        document_id=document_id,
        disposition="approve",
        accepted_decisions=list(accepted_decisions),
    )
    progress[document_id] = entry
    return entry


def build_approved_manifest(
    catalog: ReviewCatalog,
    progress: dict[str, ReviewProgressEntry],
    path: Path,
    *,
    projection_notes,
    stored_revisions: list[str],
    cache_root: Path | None = None,
) -> dict[str, Any]:
    missing = [record.document_id for record in catalog.records if record.document_id not in progress]
    if missing:
        raise MigrationApplyDisabled("unreviewed_documents")
    selections: list[ReviewSelection] = []
    excluded: list[str] = []
    held: list[str] = []
    display_ids: list[str] = []
    for record in catalog.records:
        entry = progress[record.document_id]
        if entry.disposition == "exclude":
            excluded.append(record.document_id)
            continue
        if entry.disposition == "hold":
            held.append(record.document_id)
            continue
        selection = ReviewSelection(
            document_id=record.document_id,
            accepted_decisions=list(entry.accepted_decisions),
        )
        if rag_publishable(record, selection):
            selections.append(selection)
            continue
        if display_publishable(record, selection):
            display_ids.append(record.document_id)
            continue
        raise MigrationApplyDisabled("review_promotion_blocked")
    manifest = ApprovedMigrationManifest(
        source_fingerprint=catalog.source_fingerprint,
        projection_fingerprint=projection_fingerprint(projection_notes),
        selections=selections,
    )
    payload = manifest.model_dump()
    payload["excluded_ids"] = excluded
    payload["held_ids"] = held
    payload["display_ids"] = display_ids
    payload["projection_loaded"] = bool(projection_notes)
    payload["db_fingerprint"] = None
    payload["embedding_plan"] = initial_embedding_plan(
        stored_revisions=stored_revisions,
        cache_root=cache_root,
    )
    assert_manifest_destination(path)
    write_private_text(path, json.dumps(payload, ensure_ascii=False, indent=2))
    return {
        "written": True,
        "approved_rag": len(selections),
        "display": len(display_ids),
        "excluded": len(excluded),
        "held": len(held),
        "embedding_action": payload["embedding_plan"]["action"],
        "projection_loaded": payload["projection_loaded"],
    }
