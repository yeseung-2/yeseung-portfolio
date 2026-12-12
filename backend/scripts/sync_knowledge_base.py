#!/usr/bin/env python3
"""Obsidian → JSON export + incremental Neo4j sync (user-run, local only)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.embedding import ensure_hf_cache_env
from app.ingestion.change_detection import SyncManifest, diff_manifest
from app.ingestion.incremental import build_incremental_plan
from app.ingestion.obsidian_export import ObsidianExportConfig, export_vault_to_rag_json

DEFAULT_MANIFEST = PROJECT_ROOT / ".cache" / "sync_manifest.json"
DEFAULT_EXPORT = PROJECT_ROOT / "data" / "rag_candidate.json"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Knowledge base incremental sync")
    parser.add_argument("--vault", type=Path, required=True)
    parser.add_argument("--export-out", type=Path, default=DEFAULT_EXPORT)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--confirm-apply",
        action="store_true",
        help="Required for --apply after reviewing dry-run output",
    )
    return parser.parse_args()


def _load_manifest(path: Path) -> SyncManifest | None:
    if not path.is_file():
        return None
    with path.open(encoding="utf-8") as f:
        raw = json.load(f)
    return SyncManifest(schema_version=raw.get("schema_version", "0"))


def main() -> int:
    args = _parse_args()
    ensure_hf_cache_env()

    report: dict = {"mode": "dry-run" if args.dry_run else "apply"}

    try:
        export_vault_to_rag_json(
            ObsidianExportConfig(vault_root=args.vault, stable_id_registry_path=None)
        )
    except NotImplementedError as exc:
        report["export_status"] = "not_implemented"
        report["message"] = str(exc)
        report["note"] = (
            "Change detection and incremental apply scaffolding is ready; "
            "Vault export awaits schema confirmation."
        )
        old = _load_manifest(args.manifest)
        changes = diff_manifest(old, SyncManifest(schema_version="pending"))
        plan = build_incremental_plan(changes)
        report["incremental_plan_preview"] = {
            "new": plan.embed_note_ids,
            "remove": plan.remove_note_ids,
            "metadata_only": plan.metadata_only_ids,
            "refresh_relations": plan.refresh_relations,
        }
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0

    if args.dry_run:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0

    if not args.confirm_apply:
        print(json.dumps({"error": "confirm_apply_required"}))
        return 1

    print(json.dumps({"error": "incremental_apply_not_implemented"}))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())