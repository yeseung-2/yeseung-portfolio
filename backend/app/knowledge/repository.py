"""Cypher for the management repository.

Writes are refused unless ``apply_enabled`` is set, and even then this phase
raises before a session is used. Statements address management labels only.
"""

from __future__ import annotations

from app.knowledge.errors import MigrationApplyDisabled
from app.knowledge.schema import (
    MANAGEMENT_RELATIONSHIP,
    RETRIEVAL_LABELS,
    management_schema_statements,
)

_UPSERT_DOCUMENT = """
MERGE (d:KnowledgeDocument {id: $id})
SET d.schema_version = $schema_version,
    d.type = $type,
    d.title = $title,
    d.body = $body,
    d.source = $source,
    d.source_form = $source_form,
    d.visibility = $visibility,
    d.verified = $verified,
    d.review_status = $review_status,
    d.approval = $approval,
    d.verification_scope = $verification_scope,
    d.retrieval_policy = $retrieval_policy,
    d.sensitive_public = $sensitive_public,
    d.related = $related,
    d.links = $links,
    d.publication_categories = $publication_categories,
    d.third_party = $third_party,
    d.extra_metadata = $extra_metadata,
    d.content_hash = $content_hash,
    d.embedding_input_hash = $embedding_input_hash,
    d.metadata_hash = $metadata_hash
"""

_UPSERT_RELATION = """
MATCH (s:KnowledgeDocument {id: $source_id})
MATCH (t:KnowledgeDocument {id: $target_id})
MERGE (s)-[r:DOCUMENT_RELATION {relation_key: $relation_key}]->(t)
SET r.relation_type = $relation_type,
    r.status = $status,
    r.basis = $basis,
    r.basis_hash = $basis_hash
"""

_UPSERT_DRAFT = """
MERGE (d:DocumentDraft {draft_id: $draft_id})
SET d.document_id = $document_id,
    d.base_revision = $base_revision,
    d.body = $body,
    d.content_hash = $content_hash,
    d.schema_version = $schema_version
"""

_UPSERT_REVISION = """
MERGE (r:DocumentRevision {document_id: $document_id, revision: $revision})
SET r.content_hash = $content_hash,
    r.embedding_input_hash = $embedding_input_hash,
    r.schema_version = $schema_version,
    r.published = $published
"""

_UPSERT_DISPLAY = """
MERGE (d:DisplayContent {id: $id})
SET d.kind = $kind,
    d.document_id = $document_id,
    d.retrieval_policy = 'display_only'
"""


def _reject_retrieval_labels(statement: str) -> None:
    for label in RETRIEVAL_LABELS:
        if f":{label}" in statement:
            raise MigrationApplyDisabled("management_statement_must_not_touch_retrieval_labels")


class KnowledgeRepository:
    """Management-layer repository. Separate from Note and Chunk ingestion."""

    def __init__(self, *, apply_enabled: bool = False) -> None:
        self.apply_enabled = apply_enabled

    def schema_statements(self) -> list[str]:
        statements = management_schema_statements()
        for statement in statements:
            _reject_retrieval_labels(statement)
        return statements

    def upsert_document_cypher(self) -> str:
        _reject_retrieval_labels(_UPSERT_DOCUMENT)
        return _UPSERT_DOCUMENT

    def upsert_relation_cypher(self) -> str:
        if MANAGEMENT_RELATIONSHIP not in _UPSERT_RELATION:
            raise MigrationApplyDisabled("document_relation_type_missing")
        _reject_retrieval_labels(_UPSERT_RELATION)
        return _UPSERT_RELATION

    def upsert_draft_cypher(self) -> str:
        _reject_retrieval_labels(_UPSERT_DRAFT)
        return _UPSERT_DRAFT

    def upsert_revision_cypher(self) -> str:
        _reject_retrieval_labels(_UPSERT_REVISION)
        return _UPSERT_REVISION

    def upsert_display_cypher(self) -> str:
        _reject_retrieval_labels(_UPSERT_DISPLAY)
        return _UPSERT_DISPLAY

    def execute_write(self, _session, _statement: str, _params: dict | None = None) -> None:
        if not self.apply_enabled:
            raise MigrationApplyDisabled("management_write_disabled")
        raise MigrationApplyDisabled("live_management_write_disabled")
