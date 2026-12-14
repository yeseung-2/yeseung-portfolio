#!/usr/bin/env python3
"""Obsidian import dry run. Does not write Neo4j or an export unless asked."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.ingestion.obsidian_export import ObsidianExportConfig, export_vault_to_rag_json

DEFAULT_EXPORT = BACKEND_ROOT.parent / "data" / "rag_candidate.json"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Knowledge base import dry run")
    parser.add_argument("--vault", type=Path, required=True)
    parser.add_argument("--export-out", type=Path, default=DEFAULT_EXPORT)
    parser.add_argument("--manifest", type=Path, default=None)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm-apply", action="store_true")
    parser.add_argument(
        "--write-export",
        action="store_true",
        help="Write a filtered RAG JSON to --export-out. Omit private and display-only bodies.",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    if args.apply:
        print(
            json.dumps(
                {"error": "migration_apply_disabled", "writes_executed": 0},
                ensure_ascii=False,
            )
        )
        return 2

    try:
        summary = export_vault_to_rag_json(
            ObsidianExportConfig(
                vault_root=args.vault,
                stable_id_registry_path=None,
                export_path=args.export_out if args.write_export else None,
            )
        )
    except FileNotFoundError:
        print(json.dumps({"error": "vault_not_found", "writes_executed": 0}))
        return 1
    except Exception:
        print(json.dumps({"error": "export_failed", "writes_executed": 0}))
        return 1

    summary["mode"] = "dry-run"
    summary["writes_executed"] = 0
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
