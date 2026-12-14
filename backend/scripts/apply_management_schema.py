#!/usr/bin/env python3
"""Create management-layer constraints and indexes.

Does not change Note or Chunk schema. Prints names and counts only.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.database import create_neo4j_manager
from app.knowledge.errors import MigrationApplyDisabled
from app.knowledge.schema import apply_management_schema, find_management_duplicates


def _load_env() -> None:
    import os

    path = BACKEND_ROOT / ".env"
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = value.strip().strip('"').strip("'")


def main() -> int:
    import os

    os.environ.pop("CORS_ORIGINS", None)
    _load_env()
    from app.config import get_settings as load_settings

    load_settings.cache_clear()
    parser_confirm = "--confirm-management-schema" in sys.argv
    manager = create_neo4j_manager(load_settings())
    if manager is None:
        print(json.dumps({"status": "NOT_RUN", "reason": "neo4j_not_configured"}))
        return 2
    manager.connect()
    try:
        with manager.session() as session:
            duplicates = find_management_duplicates(session)
            if not parser_confirm:
                print(json.dumps({"status": "NOT_RUN", "reason": "schema_not_confirmed", "duplicates": duplicates}))
                return 2
            try:
                result = apply_management_schema(session, confirm=True)
            except MigrationApplyDisabled as exc:
                print(json.dumps({"status": "NOT_RUN", "reason": str(exc), "duplicates": duplicates}))
                return 2
            constraints = list(
                session.run(
                    "SHOW CONSTRAINTS YIELD name RETURN name ORDER BY name"
                )
            )
            indexes = list(session.run("SHOW INDEXES YIELD name RETURN name ORDER BY name"))
    finally:
        manager.close()
    names = [row["name"] for row in constraints]
    index_names = [row["name"] for row in indexes]
    retrieval_unchanged = "note_id_unique" in names and "chunk_id_unique" in names
    print(
        json.dumps(
            {
                "status": "APPLIED" if not result["refused"] else "PARTIAL",
                "applied": result["applied"],
                "refused": result["refused"],
                "duplicates": duplicates,
                "retrieval_constraints_unchanged": retrieval_unchanged,
                "constraint_count": len(names),
                "index_count": len(index_names),
            },
            ensure_ascii=False,
        )
    )
    return 0 if retrieval_unchanged and not result["refused"] else 2


if __name__ == "__main__":
    sys.exit(main())
