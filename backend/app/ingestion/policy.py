from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from app.ingestion.schema_allowlist import (
    ALLOWED_NOTE_TYPES,
    ALLOWED_RELATION_TYPES,
    INGESTION_RELATION_ALLOWLIST,
)

DEFAULT_POLICY = {
    "allowed_relation_types": sorted(ALLOWED_RELATION_TYPES),
    "allowed_note_types": sorted(ALLOWED_NOTE_TYPES),
    "required_relation_status": "source_reviewed",
    "required_visibility": "public",
}


@lru_cache(maxsize=8)
def load_ingestion_policy(policy_path: str | None = None) -> dict:
    merged = dict(DEFAULT_POLICY)
    if policy_path:
        path = Path(policy_path)
        if path.is_file():
            with path.open(encoding="utf-8") as f:
                custom = json.load(f)
            merged.update(custom)
    merged["allowed_relation_types"] = frozenset(merged["allowed_relation_types"])
    merged["allowed_note_types"] = frozenset(merged["allowed_note_types"])
    if not merged["allowed_note_types"].issubset(ALLOWED_NOTE_TYPES):
        extra = merged["allowed_note_types"] - ALLOWED_NOTE_TYPES
        raise ValueError(f"ingestion_policy_unknown_note_types:{','.join(sorted(extra))}")
    rel = merged["allowed_relation_types"]
    if not rel.issubset(INGESTION_RELATION_ALLOWLIST):
        extra = rel - INGESTION_RELATION_ALLOWLIST
        raise ValueError(
            f"ingestion_policy_unknown_relation_types:{','.join(sorted(extra))}"
        )
    return merged


def default_policy_path() -> Path:
    return Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "ingestion_policy.json"