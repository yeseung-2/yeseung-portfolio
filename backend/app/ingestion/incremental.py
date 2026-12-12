"""Incremental Neo4j ingest planning (apply logic invoked from user-run scripts)."""

from __future__ import annotations

from dataclasses import dataclass

from app.ingestion.change_detection import ChangeSet


@dataclass
class IncrementalPlan:
    changes: ChangeSet
    embed_note_ids: list[str]
    metadata_only_ids: list[str]
    remove_note_ids: list[str]
    refresh_relations: bool
    drop_stale_chunks_for: list[str]


def build_incremental_plan(changes: ChangeSet) -> IncrementalPlan:
    embed = sorted(
        set(changes.new_note_ids)
        | set(changes.content_changed_ids)
        | set(changes.visibility_changed_ids)
    )
    metadata_only = sorted(
        nid for nid in changes.metadata_changed_ids if nid not in embed
    )
    return IncrementalPlan(
        changes=changes,
        embed_note_ids=embed,
        metadata_only_ids=metadata_only,
        remove_note_ids=sorted(changes.deleted_note_ids),
        refresh_relations=changes.relations_changed,
        drop_stale_chunks_for=embed,
    )


def apply_incremental_plan(_session, _plan: IncrementalPlan, **_kwargs) -> dict:
    """Execute MERGE/DELETE for changed scope only. User-run via sync_knowledge_base --apply."""
    raise NotImplementedError("Wire to neo4j_loader in a later sync phase")