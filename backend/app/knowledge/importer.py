"""Obsidian vault importer for the management layer.

Explicit ``relations`` entries are the only relationship source. WikiLinks,
``related``, and filenames are preserved as metadata and are not turned into
edges. Templates, generated exports, and asset binaries are excluded.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from app.ingestion.schema_allowlist import ALLOWED_RELATION_TYPES
from app.knowledge.hashing import normalize_text
from app.knowledge.models import (
    RAG_EXPORT_SCHEMA_VERSION,
    DocumentRelation,
    ImportFinding,
    KnowledgeDocument,
    build_knowledge_document,
    build_relation,
)

_SKIP_DIRS = frozenset({".obsidian", ".git", "90_Templates", "91_Export", "80_Assets"})
_DOCUMENTATION_NAMES = frozenset({"start here.md"})
_KNOWN_KEYS = frozenset(
    {
        "id",
        "type",
        "title",
        "visibility",
        "verified",
        "source",
        "status",
        "approval",
        "verification_scope",
        "retrieval_policy",
        "sensitive_public",
        "related",
        "links",
        "relations",
        "publication_categories",
        "third_party",
    }
)
_RELATION_KEYS = ("type", "target_id", "status", "basis")


class ImportResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    documents: list[KnowledgeDocument] = Field(default_factory=list)
    relations: list[DocumentRelation] = Field(default_factory=list)
    findings: list[ImportFinding] = Field(default_factory=list)
    import_order: list[str] = Field(default_factory=list)
    unresolved_duplicate_ids: list[str] = Field(default_factory=list)


def _finding(
    code: str,
    *,
    document_id: str | None = None,
    relation_key: str | None = None,
    detail: str | None = None,
) -> ImportFinding:
    return ImportFinding(
        code=code,
        document_id=document_id,
        relation_key=relation_key,
        detail=detail,
    )


def _string_list(value: object, *, code: str, document_id: str, findings: list[ImportFinding]) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        findings.append(_finding(code, document_id=document_id))
        return []
    items: list[str] = []
    for item in value:
        if not isinstance(item, str):
            findings.append(_finding(code, document_id=document_id))
            continue
        items.append(item)
    return items


def _json_safe(value: object) -> bool:
    try:
        json.dumps(value, ensure_ascii=False)
    except TypeError:
        return False
    return True


def split_frontmatter(text: str) -> tuple[str | None, str]:
    """Split YAML frontmatter. The body is returned unchanged."""
    if not text.startswith("---"):
        return None, text
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return None, text
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            raw = "".join(lines[1:index])
            body = "".join(lines[index + 1 :])
            return raw, body
    return None, text


def _relative(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _walk_markdown(root: Path) -> tuple[list[Path], list[ImportFinding]]:
    findings: list[ImportFinding] = []
    selected: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        current = Path(dirpath)
        kept: list[str] = []
        for name in dirnames:
            if name in _SKIP_DIRS or name.startswith("."):
                skipped = current / name
                count = sum(1 for _ in skipped.rglob("*") if _.is_file())
                code = {
                    "90_Templates": "template_excluded",
                    "91_Export": "export_artifact_excluded",
                    "80_Assets": "asset_excluded",
                }.get(name, "hidden_directory_excluded")
                if count:
                    findings.append(_finding(code, detail=str(count)))
                continue
            kept.append(name)
        dirnames[:] = kept
        for name in filenames:
            if name.lower() in _DOCUMENTATION_NAMES:
                findings.append(_finding("documentation_excluded"))
                continue
            if name.endswith(".md"):
                selected.append(current / name)
    selected.sort(key=lambda path: _relative(root, path))
    return selected, findings


def _parse_relations(
    document_id: str,
    raw_relations: object,
    findings: list[ImportFinding],
) -> list[DocumentRelation]:
    if raw_relations is None:
        return []
    if not isinstance(raw_relations, list):
        findings.append(_finding("invalid_relations", document_id=document_id))
        return []
    parsed: list[DocumentRelation] = []
    for item in raw_relations:
        if not isinstance(item, dict):
            findings.append(_finding("invalid_relation", document_id=document_id))
            continue
        if any(key not in item or item.get(key) in (None, "") for key in _RELATION_KEYS):
            findings.append(_finding("incomplete_relation", document_id=document_id))
            continue
        relation_type = str(item["type"])
        target_id = str(item["target_id"])
        status = str(item["status"])
        basis = str(item["basis"])
        if relation_type not in ALLOWED_RELATION_TYPES:
            findings.append(
                _finding(
                    "unsupported_relation_type",
                    document_id=document_id,
                    detail=relation_type,
                )
            )
        try:
            relation = build_relation(
                source_id=document_id,
                relation_type=relation_type,
                target_id=target_id,
                status=status,
                basis=basis,
            )
        except ValueError:
            findings.append(_finding("invalid_relation_endpoint", document_id=document_id))
            continue
        parsed.append(relation)
    return parsed


def _document_from_mapping(
    data: dict[str, Any],
    body: str,
    *,
    source_path: str,
    findings: list[ImportFinding],
) -> tuple[KnowledgeDocument | None, list[DocumentRelation]]:
    document_id = data.get("id")
    if not isinstance(document_id, str) or not document_id.strip():
        findings.append(_finding("missing_document_id"))
        return None, []
    document_id = document_id.strip()
    document_type = data.get("type")
    title = data.get("title")
    if not isinstance(document_type, str) or not document_type.strip():
        findings.append(_finding("missing_document_type", document_id=document_id))
        return None, []
    if not isinstance(title, str):
        findings.append(_finding("missing_title", document_id=document_id))
        return None, []

    extra: dict[str, Any] = {}
    for key, value in data.items():
        if key in _KNOWN_KEYS:
            continue
        if _json_safe(value):
            extra[key] = value
        else:
            findings.append(_finding("unsupported_metadata_value", document_id=document_id, detail=key))

    related = _string_list(
        data.get("related"),
        code="invalid_related_entry",
        document_id=document_id,
        findings=findings,
    )
    links = _string_list(
        data.get("links"),
        code="invalid_links_entry",
        document_id=document_id,
        findings=findings,
    )
    categories_raw = data.get("publication_categories")
    categories: list[str] = []
    if categories_raw is not None:
        categories = _string_list(
            categories_raw,
            code="invalid_publication_categories",
            document_id=document_id,
            findings=findings,
        )
    verified = data.get("verified")
    if verified is not None and not isinstance(verified, bool):
        findings.append(_finding("invalid_verified", document_id=document_id))
        verified = None
    sensitive = data.get("sensitive_public")
    if sensitive is not None and not isinstance(sensitive, bool):
        findings.append(_finding("invalid_sensitive_public", document_id=document_id))
        sensitive = None
    third_party = data.get("third_party")
    if third_party is not None and not isinstance(third_party, str):
        findings.append(_finding("invalid_third_party", document_id=document_id))
        third_party = None

    try:
        document = build_knowledge_document(
            document_id=document_id,
            document_type=document_type.strip(),
            title=title,
            body=body,
            source=data.get("source"),
            visibility=data.get("visibility") if isinstance(data.get("visibility"), str) else None,
            verified=verified if isinstance(verified, bool) else None,
            review_status=data.get("status") if isinstance(data.get("status"), str) else None,
            approval=data.get("approval") if isinstance(data.get("approval"), str) else None,
            verification_scope=(
                data.get("verification_scope")
                if isinstance(data.get("verification_scope"), str)
                else None
            ),
            retrieval_policy=(
                data.get("retrieval_policy")
                if isinstance(data.get("retrieval_policy"), str)
                else None
            ),
            sensitive_public=sensitive if isinstance(sensitive, bool) else None,
            related=related,
            links=links,
            publication_categories=categories,
            third_party=third_party,
            extra_metadata=extra,
            source_path=source_path,
        )
    except (TypeError, ValueError) as exc:
        code = str(exc) if str(exc) in {"source_item_not_string", "source_must_be_string_or_list"} else "invalid_document"
        findings.append(_finding(code, document_id=document_id))
        return None, []

    relations = _parse_relations(document_id, data.get("relations"), findings)
    return document, relations


def import_vault(vault_root: Path) -> ImportResult:
    root = Path(vault_root)
    if not root.is_dir():
        raise FileNotFoundError(f"vault_not_found:{root}")

    paths, findings = _walk_markdown(root)
    parsed: list[tuple[str, KnowledgeDocument, list[DocumentRelation]]] = []
    for path in paths:
        relative = _relative(root, path)
        try:
            with path.open(encoding="utf-8", newline="") as handle:
                text = handle.read()
        except UnicodeDecodeError:
            findings.append(_finding("not_utf8"))
            continue
        raw, body = split_frontmatter(text)
        if raw is None:
            findings.append(_finding("missing_frontmatter"))
            continue
        try:
            loaded = yaml.safe_load(raw)
        except yaml.YAMLError:
            findings.append(_finding("frontmatter_parse_error"))
            continue
        if not isinstance(loaded, dict):
            findings.append(_finding("frontmatter_not_object"))
            continue
        document, relations = _document_from_mapping(
            loaded,
            body,
            source_path=relative,
            findings=findings,
        )
        if document is not None:
            parsed.append((relative, document, relations))

    counts: dict[str, int] = {}
    for _, document, _ in parsed:
        counts[document.id] = counts.get(document.id, 0) + 1
    duplicate_ids = sorted(document_id for document_id, count in counts.items() if count > 1)
    for document_id in duplicate_ids:
        findings.append(_finding("duplicate_id", document_id=document_id))

    documents: list[KnowledgeDocument] = []
    relations: list[DocumentRelation] = []
    import_order: list[str] = []
    for _, document, document_relations in parsed:
        if document.id in counts and counts[document.id] > 1:
            continue
        documents.append(document)
        relations.extend(document_relations)
        import_order.append(document.id)

    known = {document.id for document in documents}
    for relation in relations:
        if relation.target_id not in known or relation.source_id not in known:
            findings.append(
                _finding(
                    "missing_relation_target",
                    document_id=relation.source_id,
                    relation_key=relation.relation_key,
                )
            )

    findings.sort(key=lambda item: (item.code, item.document_id or "", item.relation_key or "", item.detail or ""))
    return ImportResult(
        documents=documents,
        relations=relations,
        findings=findings,
        import_order=import_order,
        unresolved_duplicate_ids=duplicate_ids,
    )


def render_markdown(document: KnowledgeDocument, relations: list[DocumentRelation] | None = None) -> str:
    """Deterministic Markdown. Original body bytes are appended unchanged."""
    metadata: dict[str, Any] = {
        "approval": document.approval,
        "id": document.id,
        "links": document.links,
        "related": document.related,
        "retrieval_policy": document.retrieval_policy,
        "source": (
            document.source[0]
            if document.source_form == "string" and len(document.source) == 1
            else document.source
        ),
        "status": document.review_status,
        "title": document.title,
        "type": document.type,
        "verification_scope": document.verification_scope,
        "verified": document.verified,
        "visibility": document.visibility,
    }
    if document.sensitive_public is not None:
        metadata["sensitive_public"] = document.sensitive_public
    if document.publication_categories:
        metadata["publication_categories"] = document.publication_categories
    if document.third_party is not None:
        metadata["third_party"] = document.third_party
    for key, value in document.extra_metadata.items():
        if key not in metadata:
            metadata[key] = value
    owned = [relation for relation in (relations or []) if relation.source_id == document.id]
    if owned:
        metadata["relations"] = [
            {
                "basis": relation.basis,
                "status": relation.status,
                "target_id": relation.target_id,
                "type": relation.relation_type,
            }
            for relation in sorted(owned, key=lambda item: item.relation_key)
        ]
    cleaned = {key: value for key, value in metadata.items() if value is not None}
    dumped = yaml.safe_dump(cleaned, allow_unicode=True, sort_keys=True)
    return f"---\n{dumped}---\n{document.body}"


def summarize_import(result: ImportResult) -> dict[str, Any]:
    """Counts, ids, and reason codes. Paths, titles, and bodies are omitted."""
    counts: dict[str, int] = {}
    ids_by_code: dict[str, list[str]] = {}
    unsupported: set[str] = set()
    for finding in result.findings:
        counts[finding.code] = counts.get(finding.code, 0) + 1
        if finding.document_id:
            ids_by_code.setdefault(finding.code, [])
            if finding.document_id not in ids_by_code[finding.code]:
                ids_by_code[finding.code].append(finding.document_id)
        if finding.code == "unsupported_relation_type" and finding.detail:
            unsupported.add(finding.detail)
    for values in ids_by_code.values():
        values.sort()
    return {
        "document_count": len(result.documents),
        "relation_count": len(result.relations),
        "import_order": list(result.import_order),
        "unresolved_duplicate_ids": list(result.unresolved_duplicate_ids),
        "finding_counts": dict(sorted(counts.items())),
        "finding_document_ids": dict(sorted(ids_by_code.items())),
        "unsupported_relation_types": sorted(unsupported),
    }


def baseline_rag_payload(result: ImportResult) -> dict[str, Any]:
    """Public RAG JSON. Private, display-only, and unapproved bodies are omitted."""
    notes = []
    eligible_ids: set[str] = set()
    for document in result.documents:
        if document.id in result.unresolved_duplicate_ids:
            continue
        if document.visibility != "public":
            continue
        if document.verified is not True:
            continue
        if document.approval in {None, "not_approved", "pending"}:
            continue
        if document.retrieval_policy in {None, "excluded", "display_only"}:
            continue
        if document.sensitive_public is True:
            continue
        if document.type in {"private", "contact"}:
            continue
        eligible_ids.add(document.id)
        notes.append(
            {
                "id": document.id,
                "type": document.type,
                "title": document.title,
                "source": list(document.source),
                "visibility": document.visibility,
                "verified": document.verified,
                "verification_scope": document.verification_scope or "",
                "text": normalize_text(document.body),
                "source_path": document.source_path,
            }
        )
    notes.sort(key=lambda item: item["id"])
    relations = [
        {
            "source_id": relation.source_id,
            "type": relation.relation_type,
            "target_id": relation.target_id,
            "status": relation.status,
            "basis": relation.basis,
        }
        for relation in result.relations
        if relation.source_id in eligible_ids and relation.target_id in eligible_ids
    ]
    relations.sort(key=lambda item: (item["source_id"], item["type"], item["target_id"]))
    return {
        "schema_version": RAG_EXPORT_SCHEMA_VERSION,
        "notes": notes,
        "relations": relations,
    }
