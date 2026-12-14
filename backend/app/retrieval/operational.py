"""Operational retrieval policy. Evaluation scripts do not use this module.

A note is searchable only when its source document is published and the note is
owned by the management layer. The same rule is applied three times: in the
search Cypher, in the pipeline, and to the final evidence right before the
prompt is built.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.knowledge.sanitizer import restricted_line_codes

if TYPE_CHECKING:
    from app.retrieval.models import EvidenceItem
    from app.retrieval.store import RetrievalStore

OPERATIONAL_BLOCKED_NOTE_IDS = frozenset({"PRO-001"})


def operational_cypher_filter(variable: str) -> str:
    """Predicate for operational search. ``$blocked_ids`` must be bound."""
    return (
        f" AND {variable}.managed_publication = true"
        f" AND NOT {variable}.id IN $blocked_ids"
        " AND EXISTS {"
        f" MATCH (d:KnowledgeDocument {{id: {variable}.id}})"
        " WHERE d.publication_applied = true }"
    )


def operational_retrieval_policy(base: dict) -> dict:
    """Search only published, managed notes. PRO-001 stays excluded."""
    policy = dict(base)
    policy["operational_managed_only"] = True
    policy["blocked_note_ids"] = frozenset(policy.get("blocked_note_ids") or ()) | OPERATIONAL_BLOCKED_NOTE_IDS
    policy["rag_exclude_note_ids"] = frozenset(policy.get("rag_exclude_note_ids") or ()) | OPERATIONAL_BLOCKED_NOTE_IDS
    return policy


def recheck_evidence(
    store: RetrievalStore, evidence: list[EvidenceItem], policy: dict
) -> list[EvidenceItem]:
    """Last check before evidence reaches an LLM.

    Reads each note again, so a document unpublished after the search is
    dropped. Text with a restricted personal-data pattern is dropped even when
    its document was approved.
    """

    from app.retrieval.pipeline import is_eligible

    kept: list[EvidenceItem] = []
    for item in evidence:
        note = store.get_note(item.note_id)
        if note is None or not is_eligible(note, policy):
            continue
        if note.text != item.text or note.title != item.title:
            continue
        if restricted_line_codes("\n".join([item.title, item.text, *item.source])):
            continue
        kept.append(item)
    return kept
