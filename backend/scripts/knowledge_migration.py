#!/usr/bin/env python3
"""Read-only knowledge inventory and migration dry run.

--apply does not connect and does not write. Embedding models are not loaded.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import get_settings
from app.database import Neo4jManager
from app.knowledge.backup import export_backup
from app.knowledge.errors import MigrationApplyDisabled
from app.knowledge.importer import import_vault, summarize_import
from app.knowledge.inventory import collect_inventory
from app.knowledge.migration import apply_migration, build_migration_report, plan_migration
from app.knowledge.models import MigrationPlan, ProjectionSnapshot
from app.knowledge.publication import (
    PublicationBatch,
    evaluate_publication,
    load_strict_publication_policy,
)

SNAPSHOT_PATH = PROJECT_ROOT / ".cache" / "knowledge-migration" / "evaluation-snapshot.json"
_POLICY_CODES = {
    "publication_policy_missing",
    "publication_policy_not_found",
    "approved_categories_not_configured",
}


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Knowledge migration dry run")
    parser.add_argument("--vault", type=Path)
    parser.add_argument("--publication-policy", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm-apply", action="store_true")
    parser.add_argument("--skip-inventory", action="store_true")
    parser.add_argument("--write-evaluation-snapshot", action="store_true")
    parser.add_argument("--write-legacy-manifest", action="store_true")
    parser.add_argument("--apply-live", action="store_true")
    parser.add_argument("--permit-live", action="store_true")
    parser.add_argument("--approved-manifest", type=Path)
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--plan-confirmed", action="store_true")
    parser.add_argument("--pii-cleared", action="store_true")
    return parser.parse_args()


def _print(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def main() -> int:
    args = _parse_args()
    if args.apply_live:
        from app.knowledge.live_apply import apply_confirmed
        from app.knowledge.neo4j_repository import MigrationVerificationError, missing_live_gates

        missing = missing_live_gates(
            permit_live=args.permit_live,
            approved_manifest=args.approved_manifest,
            backup_path=args.backup,
            snapshot_path=SNAPSHOT_PATH,
            plan_confirmed=args.plan_confirmed,
            pii_cleared=args.pii_cleared,
        )
        if args.vault is None:
            missing.append("vault_required")
        if missing:
            _print({"error": "live_apply_blocked", "missing": missing, "writes_executed": 0})
            return 2
        try:
            result = apply_confirmed(
                vault=args.vault,
                policy_path=args.publication_policy or (PROJECT_ROOT / "data" / "publication_policy.json"),
                approved_manifest=args.approved_manifest,
                backup_path=args.backup,
                snapshot_path=SNAPSHOT_PATH,
                plan_confirmed=args.plan_confirmed,
                pii_cleared=args.pii_cleared,
                permit_live=True,
                manager=Neo4jManager(get_settings()),
            )
        except MigrationVerificationError as exc:
            _print({"error": str(exc), "verified": False, "committed": True, "writes_executed": 1})
            return 2
        except MigrationApplyDisabled as exc:
            _print({"error": str(exc), "writes_executed": 0})
            return 2
        verified = bool(result.get("verified"))
        _print({"verified": verified, "writes_executed": result.get("live_writes", 0)})
        return 0 if verified else 2
    if args.apply or args.confirm_apply:
        try:
            apply_migration(MigrationPlan())
        except MigrationApplyDisabled as exc:
            _print({"error": str(exc), "writes_executed": 0})
            return 2
        _print({"error": "migration_apply_disabled", "writes_executed": 0})
        return 2
    if not args.dry_run:
        _print({"error": "dry_run_required", "writes_executed": 0})
        return 2
    if args.vault is None:
        _print({"error": "vault_required", "writes_executed": 0})
        return 2

    try:
        imported = import_vault(args.vault)
    except FileNotFoundError:
        _print({"error": "vault_not_found", "writes_executed": 0})
        return 1
    except Exception:
        _print({"error": "import_failed", "writes_executed": 0})
        return 1

    policy_error = None
    batch = PublicationBatch(ok=False, policy_error="publication_policy_missing")
    policy_path = args.publication_policy or (PROJECT_ROOT / "data" / "publication_policy.json")
    try:
        policy = load_strict_publication_policy(policy_path)
        batch = evaluate_publication(imported.documents, imported.relations, policy)
    except Exception as exc:
        message = str(exc)
        policy_error = message if message in _POLICY_CODES else type(exc).__name__
        batch = PublicationBatch(ok=False, policy_error=policy_error)

    inventory_payload: dict | None = None
    snapshot = ProjectionSnapshot()
    snapshot_manifest = None
    compare = False
    if not args.skip_inventory:
        try:
            get_settings.cache_clear()
            manager = Neo4jManager(get_settings())
            manager.connect()
            try:
                with manager.session() as session:
                    inventory, snapshot = collect_inventory(session)
                    compare = inventory.projection_loaded
                    inventory_payload = inventory.model_dump(mode="json")
                    if args.write_evaluation_snapshot:
                        try:
                            snapshot_manifest = export_backup(
                                session,
                                SNAPSHOT_PATH,
                                confirm_backup=True,
                                purpose="evaluation_snapshot",
                            ).model_dump(mode="json")
                        except Exception as exc:
                            snapshot_manifest = {"error": type(exc).__name__}
            finally:
                manager.close()
        except Exception as exc:
            inventory_payload = {"connected": False, "error": type(exc).__name__}
            compare = False

    summary = summarize_import(imported)
    migration_payload: dict
    if batch.policy_error or not compare:
        migration_payload = {
            "writes_executed": 0,
            "apply_enabled": False,
            "compared_with_projection": False,
            "policy_error": batch.policy_error,
        }
    else:
        plan = plan_migration(
            imported.documents,
            imported.relations,
            snapshot,
            batch.decisions,
            batch.relations,
            unresolved_duplicate_ids=imported.unresolved_duplicate_ids,
            expected_embedding_revision=None,
        )
        report = build_migration_report(
            plan,
            exclusion_counts=summary["finding_counts"],
            unresolved_duplicate_ids=imported.unresolved_duplicate_ids,
            unsupported_relation_types=summary["unsupported_relation_types"],
            notes=[
                "dry_run_only",
                "embedding_model_not_loaded",
                "current_revision_not_compared",
                "rejected_publication_retains_previous_version",
            ],
        )
        migration_payload = report.model_dump(mode="json")
        migration_payload["compared_with_projection"] = True

    legacy_manifest = None
    if args.write_legacy_manifest:
        legacy_manifest = _write_legacy_manifest(imported, policy if batch.policy_error is None else None, snapshot)

    _print(
        {
            "writes_executed": 0,
            "apply_enabled": False,
            "import": summary,
            "policy_error": batch.policy_error,
            "publication_rejected": sum(1 for item in batch.decisions if item.errors),
            "rag_accepted": sum(1 for item in batch.decisions if item.rag_accepted),
            "display_accepted": sum(1 for item in batch.decisions if item.display_accepted),
            "inventory": inventory_payload,
            "migration": migration_payload,
            "evaluation_snapshot": snapshot_manifest,
            "legacy_manifest": legacy_manifest,
        }
    )
    return 0


def _write_legacy_manifest(imported, policy, snapshot: ProjectionSnapshot) -> dict:
    from app.knowledge.legacy import (
        assess_vector_reuse,
        projection_fingerprint,
        review_corpus,
        source_fingerprint,
        summarize_review,
        write_legacy_manifest,
    )

    if policy is None:
        return {"written": False, "error": "publication_policy_missing"}
    dest = PROJECT_ROOT / ".cache" / "knowledge-migration" / "legacy-adaptation-manifest.json"
    records, relations = review_corpus(imported.documents, imported.relations, policy)
    rag_notes: list = []
    rag_path = PROJECT_ROOT / "data" / "rag_candidate.json"
    if rag_path.is_file():
        rag_notes = json.loads(rag_path.read_text(encoding="utf-8")).get("notes") or []
    reuse = assess_vector_reuse(imported.documents, rag_notes, snapshot.notes)
    summary = summarize_review(records, relations, reuse)
    write_legacy_manifest(
        dest,
        {
            "source_fingerprint": source_fingerprint(imported.documents, imported.relations),
            "projection_fingerprint": projection_fingerprint(snapshot.notes),
            "documents": [item.model_dump() for item in records],
            "relations": [item.model_dump() for item in relations],
        },
    )
    write_legacy_manifest(dest.with_name("readiness-summary.json"), summary)
    return {
        "written": True,
        "unique_documents": summary["unique_documents"],
        "reason_counts": summary["reason_counts"],
        "reuse_counts": summary["reuse_counts"],
        "manual_review_count": summary["manual_review_count"],
        "relation_count": summary["relation_count"],
        "placement_counts": summary["placement_counts"],
        "management_only_type_count": summary["management_only_type_count"],
    }


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        _print = None
        print(json.dumps({"error": type(exc).__name__, "writes_executed": 0}))
        raise SystemExit(1)
