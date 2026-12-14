"""Plan or apply a source transfer. This is not the RAG migration command.

The default is a read-only plan. Applying writes only when both ``--apply``
and ``--confirm-source-transfer`` are present. Bodies are not printed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.knowledge.hashing import sha256_text
from app.knowledge.importer import import_vault
from app.knowledge.review_service import load_progress
from app.knowledge.sanitizer import restricted_line_codes
from app.knowledge.source_transfer import approved_transfer_blockers, build_source_transfer_plan

PROJECT_ROOT = BACKEND_ROOT.parent
APPROVED_PLAN = PROJECT_ROOT / ".cache" / "knowledge-migration" / "source-transfer-plan-07-4e.json"
OPERATIONAL_BACKUP = PROJECT_ROOT / ".cache" / "knowledge-migration" / "operational-recovery-2026-12-14.json"
EVALUATION_SNAPSHOT = PROJECT_ROOT / ".cache" / "knowledge-migration" / "evaluation-snapshot.json"
_RAG_KEYS = ("notes", "chunks", "has_chunk", "semantic_relationships")


def _load():
    vault = os.environ.get("KNOWLEDGE_VAULT_PATH")
    if not vault:
        print(json.dumps({"status": "NOT_RUN", "reason": "vault_not_configured"}))
        return None
    try:
        imported = import_vault(Path(vault))
    except OSError:
        print(json.dumps({"status": "NOT_RUN", "reason": "vault_unreadable"}))
        return None
    progress_path = os.environ.get("KNOWLEDGE_REVIEW_PROGRESS")
    progress = {}
    if progress_path and Path(progress_path).is_file():
        progress = load_progress(Path(progress_path))
    return imported, progress


def _plan_payload(imported, progress) -> dict[str, object]:
    plan = build_source_transfer_plan(imported.documents, imported.relations, progress)
    summary = plan.summary()
    pending = set(summary["pending_sensitive_ids"])
    cleanup = []
    for document in imported.documents:
        if document.id not in pending:
            continue
        cleanup.append(
            {
                "document_id": document.id,
                "removal_codes": restricted_line_codes(f"{document.title}\n{document.body}"),
            }
        )
    summary["pending_cleanup"] = cleanup
    summary["vault_modified"] = False
    return summary


def _plain(value: object) -> object:
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return float(value)
    return str(value)


def _layer_hash(payload: dict, key: str) -> str:
    encoded = json.dumps(_plain(payload.get(key)), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return sha256_text(f"rag-layer-v1\n{key}\n{encoded}")


def _file_sha256(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _backup_blockers(session) -> tuple[list[str], dict[str, str]]:
    from app.knowledge.backup import read_backup_payload, verify_restore_payload
    from app.knowledge.models import BackupManifest

    blockers: list[str] = []
    if not EVALUATION_SNAPSHOT.is_file():
        blockers.append("evaluation_snapshot_missing")
    if not OPERATIONAL_BACKUP.is_file() or not OPERATIONAL_BACKUP.with_suffix(".manifest.json").is_file():
        return blockers + ["operational_backup_missing"], {}
    payload = json.loads(OPERATIONAL_BACKUP.read_text(encoding="utf-8"))
    manifest = BackupManifest.model_validate(
        json.loads(OPERATIONAL_BACKUP.with_suffix(".manifest.json").read_text(encoding="utf-8"))
    )
    try:
        mismatches = verify_restore_payload(manifest, payload)
    except ValueError as exc:
        return blockers + [f"backup_unreadable:{exc}"], {}
    if mismatches:
        blockers.append("backup_integrity_mismatch")
    if (
        manifest.note_count != 81
        or manifest.chunk_count != 81
        or manifest.has_chunk_count != 81
        or manifest.semantic_relation_count != 121
    ):
        blockers.append("backup_count_mismatch")
    live = read_backup_payload(session)
    hashes = {key: _layer_hash(live, key) for key in _RAG_KEYS}
    for key in _RAG_KEYS:
        if hashes[key] != _layer_hash(payload, key):
            blockers.append(f"live_rag_differs_from_backup:{key}")
    return blockers, hashes


def _prewrite_blockers(imported, progress) -> tuple[list[str], dict[str, str], str]:
    if not APPROVED_PLAN.is_file():
        return ["approved_plan_missing"], {}, ""
    approved = json.loads(APPROVED_PLAN.read_text(encoding="utf-8"))
    snapshot_hash = _file_sha256(EVALUATION_SNAPSHOT) if EVALUATION_SNAPSHOT.is_file() else ""
    from app.config import get_settings
    from app.database import create_neo4j_manager
    from app.knowledge.operational_inventory import read_operational_inventory

    manager = create_neo4j_manager(get_settings())
    if manager is None:
        return ["neo4j_not_configured"], {}, snapshot_hash
    manager.connect()
    try:
        with manager.session() as session:
            inventory = read_operational_inventory(session)
            backup_blockers, rag_hashes = _backup_blockers(session)
    finally:
        manager.close()
    blockers = approved_transfer_blockers(
        approved=approved,
        documents=imported.documents,
        relations=imported.relations,
        progress=progress,
        inventory=inventory,
    )
    return backup_blockers + blockers, rag_hashes, snapshot_hash


def main() -> int:
    parser = argparse.ArgumentParser(description="Plan a source transfer. Apply requires an explicit confirm flag.")
    parser.add_argument("--apply", action="store_true", help="Write the planned source documents")
    parser.add_argument(
        "--confirm-source-transfer",
        action="store_true",
        help="Required with --apply. This flag is the storage approval for that run.",
    )
    args = parser.parse_args()
    loaded = _load()
    if loaded is None:
        return 2
    imported, progress = loaded
    summary = _plan_payload(imported, progress)
    if not args.apply:
        print(json.dumps({"status": "PLANNED", **summary}, ensure_ascii=False, indent=2))
        return 0
    if not args.confirm_source_transfer:
        print(json.dumps({"status": "NOT_RUN", "reason": "source_transfer_not_confirmed", **summary}, ensure_ascii=False))
        return 2
    blockers, rag_before, snapshot_before = _prewrite_blockers(imported, progress)
    if blockers:
        print(
            json.dumps(
                {
                    "status": "NOT_RUN",
                    "reason": "approved_plan_mismatch",
                    "blockers": blockers,
                    "writes_executed": 0,
                    "approved_plan_rewritten": False,
                },
                ensure_ascii=False,
            )
        )
        return 2
    from app.config import get_settings
    from app.database import create_neo4j_manager
    from app.knowledge.neo4j_persistent import apply_confirmed_source_transfer
    from app.knowledge.source_store import SourceStorageError

    manager = create_neo4j_manager(get_settings())
    if manager is None:
        print(json.dumps({"status": "NOT_RUN", "reason": "neo4j_not_configured", "writes_executed": 0}))
        return 2
    manager.connect()
    try:
        try:
            result = apply_confirmed_source_transfer(
                manager,
                imported.documents,
                imported.relations,
                progress,
                confirm=True,
            )
        except SourceStorageError as exc:
            print(json.dumps({"status": "FAILED", "reason": exc.code, "writes_executed": "unknown"}))
            return 2
        post = _post_transfer_check(manager, rag_before, snapshot_before, set(result["stored_ids"]))
    finally:
        manager.close()
    status = "APPLIED" if post["ok"] else "FAILED"
    print(json.dumps({"status": status, **result, "post_check": post}, ensure_ascii=False, indent=2))
    return 0 if post["ok"] else 2


def _post_transfer_check(manager, rag_before: dict[str, str], snapshot_before: str, stored_ids: set[str]) -> dict[str, object]:
    from app.knowledge.backup import read_backup_payload
    from app.knowledge.cypher_guard import run_read

    problems: list[str] = []
    snapshot_after = _file_sha256(EVALUATION_SNAPSHOT) if EVALUATION_SNAPSHOT.is_file() else ""
    if snapshot_after != snapshot_before:
        problems.append("evaluation_snapshot_changed")
    from app.knowledge.neo4j_persistent import Neo4jPersistentSource

    store = Neo4jPersistentSource(manager)
    approved = json.loads(APPROVED_PLAN.read_text(encoding="utf-8"))
    approved_rows = {
        row["document_id"]: row for row in approved.get("documents") or [] if isinstance(row, dict)
    }
    held = ("ACT-002", "CAR-002", "PRJ-001-V1", "PRJ-004", "PRJ-006", "PRJ-007")
    forbidden = ("PRO-001", "PRO-002", "PRIVATE-001")
    with manager.session() as session:
        live = read_backup_payload(session)
        counts = run_read(
            session,
            """
            MATCH (d:KnowledgeDocument)
            WITH count(d) AS documents
            OPTIONAL MATCH ()-[r:DOCUMENT_RELATION]->()
            WITH documents, count(r) AS relations, count(DISTINCT r.relation_key) AS relation_keys
            OPTIONAL MATCH (a:KnowledgeDocument)-[rel:DOCUMENT_RELATION]->(b:KnowledgeDocument)
            WITH documents, relations, relation_keys, count(rel) AS linked
            OPTIONAL MATCH (n:Note)
            WITH documents, relations, relation_keys, linked, count(n) AS notes
            OPTIONAL MATCH (c:Chunk)
            WITH documents, relations, relation_keys, linked, notes, count(c) AS chunks
            OPTIONAL MATCH (:Note)-[h:HAS_CHUNK]->(:Chunk)
            WITH documents, relations, relation_keys, linked, notes, chunks, count(h) AS has_chunk
            OPTIONAL MATCH (a:Note)-[s]->(b:Note)
            WHERE type(s) <> 'HAS_CHUNK'
            RETURN documents, relations, relation_keys, linked, notes, chunks, has_chunk, count(s) AS semantic
            """,
        )
    observed = counts[0] if counts else {}
    expected = {
        "documents": 85,
        "relations": 120,
        "relation_keys": 120,
        "linked": 120,
        "notes": 81,
        "chunks": 81,
        "has_chunk": 81,
        "semantic": 121,
    }
    for key, value in expected.items():
        if int(observed.get(key) or 0) != value:
            problems.append(f"count_mismatch:{key}")
    for key, digest in rag_before.items():
        if _layer_hash(live, key) != digest:
            problems.append(f"rag_layer_changed:{key}")
    published = 0
    revisions_ok = 0
    hold_ok = 0
    readable = 0
    for document_id in sorted(stored_ids):
        try:
            view = store.get_document(document_id)
        except KeyError:
            problems.append(f"unreadable:{document_id}")
            continue
        readable += 1
        if view.get("published"):
            published += 1
        if view.get("body") in (None, ""):
            problems.append(f"empty_body:{document_id}")
        expected = approved_rows.get(document_id) or {}
        if view.get("content_hash") != expected.get("source_content_hash"):
            problems.append(f"stored_content_hash_mismatch:{document_id}")
        if document_id in held and view.get("disposition") == expected.get("disposition"):
            hold_ok += 1
        if document_id == "ACT-002" and view.get("disposition") != "hold":
            problems.append("act_002_hold_missing")
    if published:
        problems.append("published_documents_present")
    if hold_ok != len(held):
        problems.append("held_disposition_mismatch")
    for document_id in forbidden:
        try:
            store.get_document(document_id)
        except KeyError:
            continue
        problems.append(f"forbidden_document_stored:{document_id}")
    revision_rows = store._read(
        lambda mem: {
            "revisions": sum(1 for items in mem.revisions.values() if len(items) == 1 and items[0].published is False),
            "documents": len(mem.documents),
            "published": len(mem.published),
        }
    )
    revisions_ok = int(revision_rows["revisions"])
    if revisions_ok != 85 or revision_rows["documents"] != 85 or revision_rows["published"] != 0:
        problems.append("revision_or_publication_mismatch")
    return {
        "ok": not problems,
        "problems": problems,
        "knowledge_documents": int(observed.get("documents") or 0),
        "document_relations": int(observed.get("relations") or 0),
        "distinct_relation_keys": int(observed.get("relation_keys") or 0),
        "relations_with_stored_endpoints": int(observed.get("linked") or 0),
        "notes": int(observed.get("notes") or 0),
        "chunks": int(observed.get("chunks") or 0),
        "has_chunk": int(observed.get("has_chunk") or 0),
        "semantic_relations": int(observed.get("semantic") or 0),
        "readable_documents": readable,
        "initial_revisions": revisions_ok,
        "held_preserved": hold_ok,
        "published_count": published,
        "evaluation_snapshot_preserved": snapshot_after == snapshot_before and bool(snapshot_before),
        "rag_layers_unchanged": not any(item.startswith("rag_layer_changed:") for item in problems),
    }


if __name__ == "__main__":
    sys.exit(main())
