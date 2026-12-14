"""Sanitized PRO-001 candidate for administrator review.

``scripts/prepare_profile_candidate.py`` reads the vault and writes a private
file. The server reads only that file. Nothing reaches Neo4j until an
administrator saves the reviewed text. The document is display-only, so the
legacy PRO-001 note stays out of operational search even after publication.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from app.ingestion.pii import scan_restricted_knowledge_text
from app.knowledge.legacy import candidate_publication_categories
from app.knowledge.models import DocumentRelation, KnowledgeDocument
from app.knowledge.sanitizer import restricted_line_codes, sanitize_retrieval_body

PROFILE_ID = "PRO-001"
NEVER_TRANSFERRED = frozenset({"PRO-002", "PRIVATE-001"})
_DEFAULT = Path(__file__).resolve().parents[3] / ".cache" / "knowledge-migration" / "profile-candidate.json"


def candidate_path() -> Path:
    return Path(os.environ.get("KNOWLEDGE_PROFILE_CANDIDATE") or _DEFAULT)


def restricted_codes(*texts: str) -> list[str]:
    text = "\n".join(texts)
    codes = restricted_line_codes(text)
    for finding in scan_restricted_knowledge_text(text, context="profile"):
        code = finding.rsplit(":", 1)[-1].removesuffix("_pattern")
        if code not in codes:
            codes.append(code)
    return codes


def build_candidate(document: KnowledgeDocument, relations: list[DocumentRelation]) -> dict[str, Any]:
    """Copy only reviewed fields. Findings carry codes, never the removed text."""
    body, removed = sanitize_retrieval_body(document.body)
    source = [item for item in document.source if not restricted_codes(item)]
    scope = document.verification_scope or ""
    kept, skipped = [], []
    for relation in relations:
        if PROFILE_ID not in {relation.source_id, relation.target_id}:
            continue
        if {relation.source_id, relation.target_id} & NEVER_TRANSFERRED:
            skipped.append({"relation_type": relation.relation_type, "reason": "excluded_endpoint"})
        elif restricted_codes(relation.basis):
            skipped.append({"relation_type": relation.relation_type, "reason": "restricted_basis"})
        else:
            kept.append(relation.model_dump())
    return {
        "document_id": PROFILE_ID,
        "title": document.title,
        "body": body,
        "source": source,
        "verification_scope": "" if restricted_codes(scope) else scope,
        "category_candidates": candidate_publication_categories(document.type),
        "legacy_approval": document.approval,
        "findings": {
            "body_removed": removed,
            "remaining": restricted_codes(document.title, body, *source),
            "source_removed": len(document.source) - len(source),
            "scope_removed": bool(restricted_codes(scope)),
            # Related and link lists name excluded documents. They are not copied.
            "metadata_dropped": sorted(
                ["related", "links", *document.extra_metadata]
                if document.extra_metadata
                else ["related", "links"]
            ),
        },
        "relations": kept,
        "relations_skipped": skipped,
    }


def load_candidate() -> dict[str, Any] | None:
    path = candidate_path()
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))
