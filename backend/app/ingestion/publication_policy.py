from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.ingestion.schema_allowlist import PublicationPolicyError

DEFAULT_PUBLICATION_POLICY_PATHS = (
    "publication_policy.json",
    "data/publication_policy.json",
    "evaluation/publication_policy.json",
)


def _validate_publication_raw(raw: object) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise PublicationPolicyError("publication_policy_not_object")
    if "approved_categories" in raw and not isinstance(raw["approved_categories"], list):
        raise PublicationPolicyError("approved_categories_must_be_list")
    if "blocked_note_ids" in raw and not isinstance(raw["blocked_note_ids"], list):
        raise PublicationPolicyError("blocked_note_ids_must_be_list")
    if "contact_photo_note_ids" in raw and not isinstance(
        raw["contact_photo_note_ids"], list
    ):
        raise PublicationPolicyError("contact_photo_note_ids_must_be_list")
    return raw


def _build_rag_exclude_note_ids(raw: dict[str, Any]) -> frozenset[str]:
    blocked = {str(x) for x in (raw.get("blocked_note_ids") or [])}
    contact_photo_ids = {str(x) for x in (raw.get("contact_photo_note_ids") or [])}
    if raw.get("contact_photo") == "public_approved_display_only":
        blocked.update(contact_photo_ids)
    exclude_rag = {str(x) for x in (raw.get("exclude_from_rag_note_ids") or [])}
    blocked.update(exclude_rag)
    return frozenset(blocked)


def _normalize_loaded_publication(raw: dict[str, Any], *, source_path: str | None) -> dict:
    _validate_publication_raw(raw)
    require_verified = bool(raw.get("require_verified", True))
    if raw.get("unverified") == "exclude_from_rag":
        require_verified = True

    publication_approved_note_types = None
    if raw.get("allowed_note_types"):
        publication_approved_note_types = frozenset(
            str(t) for t in raw["allowed_note_types"]
        )

    approved_categories = raw.get("approved_categories")
    if approved_categories is not None:
        approved_categories = [str(c) for c in approved_categories]

    return {
        "required_visibility": raw.get("required_visibility", "public"),
        "require_verified": require_verified,
        "publication_approved_note_types": publication_approved_note_types,
        "approved_categories": approved_categories,
        "allowed_note_types": raw.get("allowed_note_types"),
        "allowed_relation_status": raw.get("allowed_relation_status"),
        "blocked_note_ids": frozenset(str(x) for x in (raw.get("blocked_note_ids") or [])),
        "rag_exclude_note_ids": _build_rag_exclude_note_ids(raw),
        "profile_hub_note_ids": frozenset(
            str(x) for x in (raw.get("profile_hub_note_ids") or [])
        ),
        "graph_expansion": raw.get("graph_expansion") or {},
        "third_party_handling": raw.get("third_party"),
        "default_visibility_policy": raw.get("default"),
        "contact_photo_policy": raw.get("contact_photo"),
        "deployment": raw.get("deployment"),
        "approved_date": raw.get("approved_date"),
        "_source_path": source_path,
    }


@lru_cache(maxsize=8)
def load_publication_policy(policy_path: str | None = None) -> dict:
    path: Path | None = Path(policy_path) if policy_path else None

    if policy_path is not None:
        if path is None or not path.is_file():
            raise PublicationPolicyError("publication_policy_not_found")
        with path.open(encoding="utf-8") as f:
            raw = json.load(f)
        return _normalize_loaded_publication(raw, source_path=str(path))

    root = Path(__file__).resolve().parents[3]
    for rel in DEFAULT_PUBLICATION_POLICY_PATHS:
        candidate = root / rel
        if candidate.is_file():
            with candidate.open(encoding="utf-8") as f:
                raw = json.load(f)
            return _normalize_loaded_publication(raw, source_path=str(candidate))

    return {
        "required_visibility": "public",
        "require_verified": True,
        "publication_approved_note_types": None,
        "approved_categories": None,
        "allowed_note_types": None,
        "allowed_relation_status": None,
        "blocked_note_ids": frozenset(),
        "rag_exclude_note_ids": frozenset(),
        "profile_hub_note_ids": frozenset(),
        "graph_expansion": {},
        "third_party_handling": None,
        "default_visibility_policy": None,
        "contact_photo_policy": None,
        "deployment": None,
        "approved_date": None,
        "_source_path": None,
    }


def resolve_publication_policy_path(preferred: Path) -> Path:
    if preferred.is_file():
        return preferred
    root = preferred.resolve().parent
    if preferred.name == "publication_policy.json":
        for rel in ("data/publication_policy.json", "evaluation/publication_policy.json"):
            candidate = root / rel
            if candidate.is_file():
                return candidate
    return preferred


def merge_policies(ingestion: dict, publication: dict) -> dict:
    merged = dict(ingestion)
    if publication.get("required_visibility"):
        merged["required_visibility"] = publication["required_visibility"]
    if publication.get("allowed_relation_status"):
        merged["required_relation_status"] = publication["allowed_relation_status"]
    merged["require_verified"] = publication.get("require_verified", True)
    merged["publication_approved_note_types"] = publication.get(
        "publication_approved_note_types"
    )
    merged["approved_categories"] = publication.get("approved_categories")
    merged["blocked_note_ids"] = publication.get("blocked_note_ids", frozenset())
    merged["rag_exclude_note_ids"] = publication.get("rag_exclude_note_ids", frozenset())
    merged["profile_hub_note_ids"] = publication.get("profile_hub_note_ids", frozenset())
    merged["graph_expansion"] = publication.get("graph_expansion", {})
    merged["third_party_handling"] = publication.get("third_party_handling")
    merged["contact_photo_policy"] = publication.get("contact_photo_policy")
    return merged