#!/usr/bin/env python3
"""Ingest validated public notes into Neo4j (user-run)."""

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
from app.embedding import ensure_hf_cache_env
from app.ingestion.pipeline import apply_ingest, dry_run
from app.ingestion.publication_policy import resolve_publication_policy_path
from app.ingestion.schemas import ChunkStrategyName

DEFAULT_DATA = PROJECT_ROOT / "data" / "rag_candidate.json"
DEFAULT_POLICY = BACKEND_ROOT / "config" / "ingestion_policy.json"
DEFAULT_PUBLICATION = PROJECT_ROOT / "publication_policy.json"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Knowledge graph ingestion")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument(
        "--strategy",
        choices=[
            "structure",
            "markdown_headings",
            "recursive_128_20",
            "recursive_256_40",
        ],
        default="structure",
    )
    parser.add_argument("--policy", type=Path, default=DEFAULT_POLICY)
    parser.add_argument("--publication-policy", type=Path, default=DEFAULT_PUBLICATION)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--confirm-chunking-selected",
        action="store_true",
        help="Required for --apply until chunking comparison is complete",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    ensure_hf_cache_env()
    strategy: ChunkStrategyName = args.strategy
    publication_path = resolve_publication_policy_path(args.publication_policy)
    if not publication_path.is_file():
        print(
            json.dumps(
                {
                    "error": "publication_policy_not_found",
                    "path": str(args.publication_policy),
                    "checked_alternates": [
                        str(args.publication_policy),
                        str(PROJECT_ROOT / "data" / "publication_policy.json"),
                    ],
                }
            )
        )
        return 1
    pub = str(publication_path)

    if not args.data.is_file():
        print(json.dumps({"error": "data_file_not_found", "path": str(args.data)}))
        return 1

    if args.dry_run:
        summary = dry_run(
            args.data,
            strategy=strategy,
            policy_path=args.policy,
            publication_policy_path=pub,
        )
        print(
            json.dumps(
                {
                    "mode": "dry-run",
                    "ok": summary.ok,
                    "note_count": summary.note_count,
                    "eligible_notes": summary.eligible_notes,
                    "eligible_relations": summary.eligible_relations,
                    "expected_chunks": summary.expected_chunks,
                    "strategy": summary.strategy,
                    "isolated_note_count": summary.isolated_note_count,
                    "isolated_note_ids": summary.isolated_note_ids,
                    "errors": summary.errors,
                    "warnings": summary.warnings,
                    "pii_finding_count": summary.pii_finding_count,
                    "neo4j_apply_status": "deferred_until_chunking_comparison",
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0 if summary.ok else 1

    if not args.confirm_chunking_selected:
        print(
            json.dumps(
                {
                    "error": "chunking_comparison_required",
                    "message": (
                        "Run scripts/compare_chunking.py, select a strategy, then "
                        "re-run with --apply --confirm-chunking-selected"
                    ),
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 1

    get_settings.cache_clear()
    settings = get_settings()
    manager = Neo4jManager(settings)
    manager.connect()
    try:
        with manager.session() as session:
            result = apply_ingest(
                args.data,
                session,
                strategy=strategy,
                policy_path=args.policy,
                publication_policy_path=pub,
            )
        print(json.dumps({"mode": "apply", **result}, indent=2, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(json.dumps({"mode": "apply", "error": type(exc).__name__, "message": str(exc)}))
        return 1
    finally:
        manager.close()


if __name__ == "__main__":
    raise SystemExit(main())