#!/usr/bin/env python3
"""Read labels, constraints, indexes, counts, and a note fingerprint.

Does not print document bodies, embeddings, or credentials.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import get_settings
from app.database import create_neo4j_manager
from app.knowledge.filesec import write_private_text
from app.knowledge.legacy import assert_manifest_destination
from app.knowledge.operational_inventory import read_operational_inventory


def main() -> int:
    manager = create_neo4j_manager(get_settings())
    if manager is None:
        print(json.dumps({"status": "NOT_RUN", "reason": "neo4j_not_configured"}))
        return 2
    destination = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if destination is not None:
        assert_manifest_destination(destination)
    manager.connect()
    try:
        with manager.session() as session:
            inventory = read_operational_inventory(session)
    finally:
        manager.close()
    encoded = json.dumps({"status": "READ_ONLY", **inventory}, ensure_ascii=False, indent=2)
    print(encoded)
    if destination is not None:
        write_private_text(destination, encoded + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
