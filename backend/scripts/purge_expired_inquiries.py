#!/usr/bin/env python3
"""Delete inquiries older than INQUIRY_RETENTION_DAYS.

Only counts them unless INQUIRY_AUTO_DELETE=true. Nothing schedules this
script. Prints counts, not inquiry text.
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
from app.inquiries import InquiryStore


def main() -> int:
    settings = get_settings()
    manager = create_neo4j_manager(settings)
    if manager is None:
        print(json.dumps({"status": "NOT_RUN", "reason": "neo4j_not_configured"}))
        return 2
    manager.connect()
    try:
        store = InquiryStore(manager)
        days = settings.inquiry_retention_days
        expired = store.count_expired(days)
        deleted = store.delete_expired(days) if settings.inquiry_auto_delete else 0
    finally:
        manager.close()
    status = "DELETED" if settings.inquiry_auto_delete else "DRY_RUN"
    print(json.dumps({"status": status, "retention_days": days, "expired": expired, "deleted": deleted}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
