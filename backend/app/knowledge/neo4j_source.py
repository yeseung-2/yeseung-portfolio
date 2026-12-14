"""Neo4j adapter for the management layer.

Statements come from the existing management repository and address
``KnowledgeDocument`` rather than retrieval ``Note`` nodes. ``permit_live``
stays false in the application. This phase does not open the operational
database.
"""

from __future__ import annotations

from app.knowledge.errors import MigrationApplyDisabled
from app.knowledge.models import DocumentRelation, KnowledgeDocument
from app.knowledge.repository import KnowledgeRepository


class Neo4jSourceRepository:
    def __init__(self, *, permit_live: bool = False) -> None:
        self.permit_live = permit_live
        self._statements = KnowledgeRepository(apply_enabled=False)

    def upsert_document(self, session, document: KnowledgeDocument) -> None:
        self._run(
            session,
            self._statements.upsert_document_cypher(),
            {
                "id": document.id,
                "schema_version": document.schema_version,
                "type": document.type,
                "title": document.title,
                "body": document.body,
                "source": list(document.source),
                "source_form": document.source_form,
                "visibility": document.visibility,
                "verified": document.verified,
                "review_status": document.review_status,
                "approval": document.approval,
                "verification_scope": document.verification_scope,
                "retrieval_policy": document.retrieval_policy,
                "sensitive_public": document.sensitive_public,
                "related": list(document.related),
                "links": list(document.links),
                "publication_categories": list(document.publication_categories),
                "third_party": document.third_party,
                "extra_metadata": document.extra_metadata,
                "content_hash": document.content_hash,
                "embedding_input_hash": document.embedding_input_hash,
                "metadata_hash": document.metadata_hash,
            },
        )

    def upsert_relation(self, session, relation: DocumentRelation) -> None:
        self._run(
            session,
            self._statements.upsert_relation_cypher(),
            {
                "source_id": relation.source_id,
                "target_id": relation.target_id,
                "relation_key": relation.relation_key,
                "relation_type": relation.relation_type,
                "status": relation.status,
                "basis": relation.basis,
                "basis_hash": relation.basis_hash,
            },
        )

    def upsert_revision(self, session, *, document_id: str, revision: int, content_hash: str, embedding_input_hash: str, schema_version: str, published: bool) -> None:
        self._run(
            session,
            self._statements.upsert_revision_cypher(),
            {
                "document_id": document_id,
                "revision": revision,
                "content_hash": content_hash,
                "embedding_input_hash": embedding_input_hash,
                "schema_version": schema_version,
                "published": published,
            },
        )

    def _run(self, session, statement: str, params: dict) -> None:
        if ":Note" in statement or ":Chunk" in statement:
            raise MigrationApplyDisabled("management_statement_must_not_touch_retrieval_labels")
        if not self.permit_live or session is None:
            raise MigrationApplyDisabled("live_source_write_disabled")
        session.run(statement, params)


def get_neo4j_source_repository() -> Neo4jSourceRepository:
    """Operational handle. Live permission is not granted."""
    return Neo4jSourceRepository(permit_live=False)
