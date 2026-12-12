from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from app.ingestion.graph_analysis import find_isolated_note_ids
from app.ingestion.pii import scan_text_for_pii
from app.ingestion.policy import load_ingestion_policy
from app.ingestion.publication_policy import (
    PublicationPolicyError,
    load_publication_policy,
    merge_policies,
)
from app.ingestion.schemas import NoteRecord, RagDocument, RelationRecord, ValidationReport


def _load_merged_policy(
    *,
    policy_path: str | None,
    publication_policy_path: str | None,
) -> dict:
    ingestion = load_ingestion_policy(policy_path)
    publication = load_publication_policy(publication_policy_path)
    return merge_policies(ingestion, publication)


def _schema_note_allowed(note: NoteRecord, policy: dict) -> tuple[bool, str | None]:
    if note.type not in policy["allowed_note_types"]:
        return False, "note_type_not_allowed"
    if not note.text.strip():
        return False, "empty_text"
    if not note.title.strip():
        return False, "empty_title"
    return True, None


def _publication_note_allowed(note: NoteRecord, policy: dict) -> tuple[bool, str | None]:
    if note.id in policy.get("blocked_note_ids", frozenset()):
        return False, "blocked_by_publication_policy"
    if note.id in policy.get("rag_exclude_note_ids", frozenset()):
        return False, "excluded_from_rag_by_policy"
    approved_types = policy.get("publication_approved_note_types")
    if approved_types is not None and note.type not in approved_types:
        return False, "note_type_not_publication_approved"
    return True, None


def _visibility_allowed(note: NoteRecord, policy: dict) -> tuple[bool, str | None]:
    if note.visibility != policy["required_visibility"]:
        return False, "visibility_not_public"
    return True, None


def _verified_allowed(note: NoteRecord, policy: dict) -> tuple[bool, str | None]:
    if policy.get("require_verified", True) and note.verified is not True:
        return False, "not_verified"
    return True, None


def _is_eligible_note(note: NoteRecord, policy: dict) -> tuple[bool, str | None]:
    for check in (
        _schema_note_allowed,
        _publication_note_allowed,
        _visibility_allowed,
        _verified_allowed,
    ):
        ok, reason = check(note, policy)
        if not ok:
            return False, reason
    return True, None


def validate_document(
    raw: dict[str, Any],
    *,
    policy_path: str | None = None,
    publication_policy_path: str | None = None,
) -> tuple[RagDocument | None, ValidationReport]:
    report = ValidationReport()
    try:
        policy = _load_merged_policy(
            policy_path=policy_path,
            publication_policy_path=publication_policy_path,
        )
    except (PublicationPolicyError, ValueError) as exc:
        report.ok = False
        report.errors.append(str(exc))
        return None, report

    try:
        doc = RagDocument.model_validate(raw)
    except ValidationError as exc:
        report.ok = False
        report.errors.append(f"schema_validation_failed:{exc.error_count()}_errors")
        return None, report

    note_ids: dict[str, int] = {}
    for note in doc.notes:
        note_ids[note.id] = note_ids.get(note.id, 0) + 1

    for nid, count in note_ids.items():
        if count > 1:
            report.ok = False
            report.errors.append(f"duplicate_note_id:{nid}")

    eligible_ids: set[str] = set()
    for note in doc.notes:
        note_pii = []
        note_pii.extend(scan_text_for_pii(note.text, context=f"note:{note.id}:text"))
        note_pii.extend(scan_text_for_pii(note.title, context=f"note:{note.id}:title"))
        if note_pii:
            report.pii_findings.extend(note_pii)
            report.excluded_note_ids.append(note.id)
            report.warnings.append(f"pii_excluded_note:{note.id}")
            continue

        eligible, reason = _is_eligible_note(note, policy)
        if eligible:
            eligible_ids.add(note.id)
        else:
            report.excluded_note_ids.append(note.id)
            if reason:
                report.warnings.append(f"excluded_note:{note.id}:{reason}")

    report.eligible_note_ids = sorted(eligible_ids)

    note_id_set = {n.id for n in doc.notes}
    for rel in doc.relations:
        rel_key = f"{rel.source_id}->{rel.type}->{rel.target_id}"

        if rel.status != policy["required_relation_status"]:
            report.excluded_relation_keys.append(rel_key)
            report.warnings.append(f"excluded_relation:{rel_key}:status")
            continue
        if rel.type not in policy["allowed_relation_types"]:
            report.ok = False
            report.errors.append(f"invalid_relation_type:{rel.type}")
            report.excluded_relation_keys.append(rel_key)
            continue
        if rel.source_id not in note_id_set or rel.target_id not in note_id_set:
            report.ok = False
            report.errors.append(f"dangling_relation:{rel_key}")
            continue
        if rel.source_id not in eligible_ids or rel.target_id not in eligible_ids:
            report.excluded_relation_keys.append(rel_key)
            report.warnings.append(f"excluded_relation:{rel_key}:endpoint_not_eligible")
            continue
        report.eligible_relation_ids.append(rel_key)

    report.isolated_note_ids = find_isolated_note_ids(
        report.eligible_note_ids,
        doc.relations,
        report.eligible_relation_ids,
    )
    if report.isolated_note_ids:
        report.warnings.append(
            f"isolated_eligible_notes:{len(report.isolated_note_ids)}"
        )

    if report.pii_findings:
        report.warnings.append("pii_findings_require_manual_review")

    return doc, report


def filter_eligible_notes(doc: RagDocument, report: ValidationReport) -> list[NoteRecord]:
    eligible = set(report.eligible_note_ids)
    return [n for n in doc.notes if n.id in eligible]


def filter_eligible_relations(
    doc: RagDocument, report: ValidationReport
) -> list[RelationRecord]:
    allowed = set(report.eligible_relation_ids)

    def _key(rel: RelationRecord) -> str:
        return f"{rel.source_id}->{rel.type}->{rel.target_id}"

    return [r for r in doc.relations if _key(r) in allowed]