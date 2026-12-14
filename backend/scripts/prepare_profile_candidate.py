#!/usr/bin/env python3
"""Write the sanitized PRO-001 candidate. Reads the vault, writes no database."""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.knowledge.filesec import write_private_text
from app.knowledge.importer import import_vault
from app.knowledge.profile_recovery import PROFILE_ID, build_candidate, candidate_path


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: prepare_profile_candidate.py VAULT_PATH", file=sys.stderr)
        return 2
    imported = import_vault(Path(sys.argv[1]))
    document = next((item for item in imported.documents if item.id == PROFILE_ID), None)
    if document is None:
        print(json.dumps({"status": "NOT_RUN", "reason": "profile_not_found"}))
        return 2
    candidate = build_candidate(document, imported.relations)
    write_private_text(candidate_path(), json.dumps(candidate, ensure_ascii=False, indent=2))
    print(
        json.dumps(
            {
                "status": "PREPARED",
                "findings": candidate["findings"],
                "relations": len(candidate["relations"]),
                "relations_skipped": candidate["relations_skipped"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
