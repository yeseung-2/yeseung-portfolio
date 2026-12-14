#!/usr/bin/env python3
"""Write an operational recovery backup. This does not restore or delete data.

Refuses evaluation snapshot filenames. Requires ``--confirm-backup``.
The file mode is owner-read/write only.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import get_settings
from app.database import create_neo4j_manager
from app.knowledge.operational_inventory import prepare_operational_backup


def main() -> int:
    parser = argparse.ArgumentParser(description="Export an operational Neo4j backup.")
    parser.add_argument("destination", type=Path)
    parser.add_argument("--confirm-backup", action="store_true")
    args = parser.parse_args()
    if not args.confirm_backup:
        print(json.dumps({"status": "NOT_RUN", "reason": "backup_export_not_confirmed"}))
        return 2
    manager = create_neo4j_manager(get_settings())
    if manager is None:
        print(json.dumps({"status": "NOT_RUN", "reason": "neo4j_not_configured"}))
        return 2
    manager.connect()
    try:
        with manager.session() as session:
            manifest = prepare_operational_backup(session, args.destination, confirm=True)
    finally:
        manager.close()
    print(
        json.dumps(
            {
                "status": "EXPORTED",
                "payload_sha256": manifest.payload_sha256,
                "purpose": manifest.purpose,
                "note_count": manifest.note_count,
                "chunk_count": manifest.chunk_count,
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
