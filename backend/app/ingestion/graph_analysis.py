from __future__ import annotations

from app.ingestion.schemas import RelationRecord


def eligible_relation_endpoints(
    relations: list[RelationRecord],
    eligible_relation_keys: list[str],
) -> set[str]:
    key_set = set(eligible_relation_keys)
    nodes: set[str] = set()

    def _key(rel: RelationRecord) -> str:
        return f"{rel.source_id}->{rel.type}->{rel.target_id}"

    for rel in relations:
        if _key(rel) in key_set:
            nodes.add(rel.source_id)
            nodes.add(rel.target_id)
    return nodes


def find_isolated_note_ids(
    eligible_note_ids: list[str],
    relations: list[RelationRecord],
    eligible_relation_keys: list[str],
) -> list[str]:
    connected = eligible_relation_endpoints(relations, eligible_relation_keys)
    isolated = sorted(nid for nid in eligible_note_ids if nid not in connected)
    return isolated