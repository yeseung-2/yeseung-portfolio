"""Draft relations between documents.

Mixed into ``MemorySourceRepository``; methods read its state through ``self``.
"""

from __future__ import annotations

from typing import Any

from app.ingestion.schema_allowlist import ALLOWED_RELATION_TYPES, MANAGEMENT_RELATION_TYPES
from app.knowledge.models import DocumentRelation, build_relation
from app.knowledge.source_common import SourceStorageError


class RelationsMixin:
    def add_relation(self, document_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if document_id not in self.documents:
                raise KeyError(document_id)
            relation = self._relation_from_fields(document_id, fields)
            if relation.source_id not in self.documents or relation.target_id not in self.documents:
                raise SourceStorageError("missing_relation_target")
            if relation.relation_key in self.draft_relations:
                raise SourceStorageError("duplicate_relation")
            self.draft_relations[relation.relation_key] = relation
            self._remember(self.documents[document_id], "relation_add")
            return self._relation_view(document_id, relation)

    def delete_relation(self, document_id: str, relation_key: str) -> None:
        with self._lock:
            relation = self.draft_relations.get(relation_key)
            if relation is None or document_id not in {relation.source_id, relation.target_id}:
                raise KeyError(relation_key)
            self.draft_relations.pop(relation_key)
            self._remember(self.documents[document_id], "relation_delete")

    def list_relations(self) -> list[dict[str, Any]]:
        rows = []
        for relation in self.draft_relations.values():
            rows.append(self._relation_view(relation.source_id, relation))
        rows.sort(key=lambda item: item["relation_key"])
        return rows

    def _relations_touching(self, document_id: str) -> list[DocumentRelation]:
        return [
            relation
            for relation in self.draft_relations.values()
            if document_id in {relation.source_id, relation.target_id}
        ]

    def _relation_from_fields(self, document_id: str, fields: dict[str, Any]) -> DocumentRelation:
        relation_type = str(fields.get("relation_type") or "")
        if relation_type not in MANAGEMENT_RELATION_TYPES:
            raise SourceStorageError("unsupported_relation_type")
        target_id = str(fields.get("target_id") or "")
        direction = fields.get("direction")
        if direction == "outgoing":
            source_id, other_id = document_id, target_id
        elif direction == "incoming":
            source_id, other_id = target_id, document_id
        else:
            raise SourceStorageError("invalid_relation_direction")
        return build_relation(
            source_id=source_id,
            relation_type=relation_type,
            target_id=other_id,
            status=str(fields.get("status") or "source_reviewed"),
            basis=str(fields.get("basis") or ""),
        )

    def _relation_view(self, document_id: str, relation: DocumentRelation) -> dict[str, Any]:
        if relation.source_id == document_id:
            direction = "outgoing"
            other = relation.target_id
        else:
            direction = "incoming"
            other = relation.source_id
        return {
            "relation_key": relation.relation_key,
            "source_id": relation.source_id,
            "target_id": relation.target_id,
            "other_id": other,
            "relation_type": relation.relation_type,
            "direction": direction,
            "status": relation.status,
            "basis": relation.basis,
        }

    def _candidate_relations(self, document_id: str, rag: bool) -> list[DocumentRelation]:
        if not rag:
            return []
        # A linked note is not a published endpoint until its document is published.
        ready = (set(self.notes) & set(self.published)) | {document_id}
        chosen = []
        for relation in self._relations_touching(document_id):
            if relation.relation_type not in ALLOWED_RELATION_TYPES:
                continue
            # A pending relation stays a draft. It does not hold back its documents.
            if relation.status != "source_reviewed":
                continue
            if relation.source_id in ready and relation.target_id in ready:
                chosen.append(relation)
        return chosen
