"""Management-layer Neo4j schema definitions.

``apply_management_schema`` runs these statements only with ``confirm=True``.
Note and Chunk schema is refused here. Retrieval continues to use ``Note``, ``Chunk``, and the existing
semantic relationship types.
"""

from __future__ import annotations

from app.knowledge.errors import MigrationApplyDisabled

MANAGEMENT_LABELS: tuple[str, ...] = (
    "KnowledgeDocument",
    "DocumentDraft",
    "DocumentRevision",
    "PortfolioProject",
    "PortfolioSettings",
    "DisplayContent",
    "Inquiry",
)

RETRIEVAL_LABELS: tuple[str, ...] = ("Note", "Chunk")

MANAGEMENT_RELATIONSHIP = "DOCUMENT_RELATION"

# Directional identity: source_id, relation_type, target_id. The reverse edge
# is a different relation. ``relation_key`` is the uniqueness property.
_RELATION_KEY_CONSTRAINT = (
    "CREATE CONSTRAINT knowledge_document_relation_key IF NOT EXISTS "
    "FOR ()-[r:DOCUMENT_RELATION]-() REQUIRE r.relation_key IS UNIQUE"
)


def management_constraint_statements() -> list[str]:
    return [
        "CREATE CONSTRAINT knowledge_document_id IF NOT EXISTS "
        "FOR (d:KnowledgeDocument) REQUIRE d.id IS UNIQUE",
        "CREATE CONSTRAINT document_draft_id IF NOT EXISTS "
        "FOR (d:DocumentDraft) REQUIRE d.draft_id IS UNIQUE",
        "CREATE CONSTRAINT document_revision_identity IF NOT EXISTS "
        "FOR (r:DocumentRevision) REQUIRE (r.document_id, r.revision) IS NODE KEY",
        "CREATE CONSTRAINT portfolio_project_id IF NOT EXISTS "
        "FOR (p:PortfolioProject) REQUIRE p.id IS UNIQUE",
        "CREATE CONSTRAINT portfolio_settings_id IF NOT EXISTS "
        "FOR (s:PortfolioSettings) REQUIRE s.id IS UNIQUE",
        "CREATE CONSTRAINT display_content_id IF NOT EXISTS "
        "FOR (d:DisplayContent) REQUIRE d.id IS UNIQUE",
        _RELATION_KEY_CONSTRAINT,
        "CREATE CONSTRAINT inquiry_id IF NOT EXISTS "
        "FOR (i:Inquiry) REQUIRE i.id IS UNIQUE",
    ]


def management_index_statements() -> list[str]:
    return [
        "CREATE INDEX knowledge_document_type IF NOT EXISTS "
        "FOR (d:KnowledgeDocument) ON (d.type)",
        "CREATE INDEX knowledge_document_visibility IF NOT EXISTS "
        "FOR (d:KnowledgeDocument) ON (d.visibility)",
        "CREATE INDEX knowledge_document_retrieval_policy IF NOT EXISTS "
        "FOR (d:KnowledgeDocument) ON (d.retrieval_policy)",
        "CREATE INDEX document_revision_document_id IF NOT EXISTS "
        "FOR (r:DocumentRevision) ON (r.document_id)",
        "CREATE INDEX display_content_kind IF NOT EXISTS "
        "FOR (d:DisplayContent) ON (d.kind)",
        "CREATE INDEX inquiry_created_at IF NOT EXISTS "
        "FOR (i:Inquiry) ON (i.created_at)",
    ]


def management_schema_statements() -> list[str]:
    return management_constraint_statements() + management_index_statements()


def find_management_duplicates(session) -> list[str]:
    """Return duplicate or null identifier groups. No document bodies."""
    checks = {
        "knowledge_document_id": (
            "MATCH (n:KnowledgeDocument) WITH n.id AS id, count(*) AS c "
            "WHERE id IS NULL OR c > 1 RETURN 'knowledge_document_id' AS kind, count(*) AS groups"
        ),
        "document_draft_id": (
            "MATCH (n:DocumentDraft) WITH n.draft_id AS id, count(*) AS c "
            "WHERE id IS NULL OR c > 1 RETURN 'document_draft_id' AS kind, count(*) AS groups"
        ),
        "document_revision_identity": (
            "MATCH (n:DocumentRevision) WITH n.document_id AS document_id, n.revision AS revision, count(*) AS c "
            "WHERE document_id IS NULL OR revision IS NULL OR c > 1 "
            "RETURN 'document_revision_identity' AS kind, count(*) AS groups"
        ),
        "portfolio_project_id": (
            "MATCH (n:PortfolioProject) WITH n.id AS id, count(*) AS c "
            "WHERE id IS NULL OR c > 1 RETURN 'portfolio_project_id' AS kind, count(*) AS groups"
        ),
        "portfolio_settings_id": (
            "MATCH (n:PortfolioSettings) WITH n.id AS id, count(*) AS c "
            "WHERE id IS NULL OR c > 1 RETURN 'portfolio_settings_id' AS kind, count(*) AS groups"
        ),
        "display_content_id": (
            "MATCH (n:DisplayContent) WITH n.id AS id, count(*) AS c "
            "WHERE id IS NULL OR c > 1 RETURN 'display_content_id' AS kind, count(*) AS groups"
        ),
        "inquiry_id": (
            "MATCH (n:Inquiry) WITH n.id AS id, count(*) AS c "
            "WHERE id IS NULL OR c > 1 RETURN 'inquiry_id' AS kind, count(*) AS groups"
        ),
        "document_relation_key": (
            "MATCH ()-[r:DOCUMENT_RELATION]->() WITH r.relation_key AS id, count(*) AS c "
            "WHERE id IS NULL OR c > 1 RETURN 'document_relation_key' AS kind, count(*) AS groups"
        ),
    }
    found: list[str] = []
    for name, query in checks.items():
        # A check that cannot run is an error, not an absence of duplicates.
        rows = list(session.run(query))
        groups = int(rows[0]["groups"]) if rows else 0
        if groups:
            found.append(name)
    return found


def apply_management_schema(session, *, confirm: bool = False) -> dict[str, list[str]]:
    """Create management constraints and indexes.

    Refuses unless ``confirm`` is true. Does not change Note or Chunk schema.
    A statement that the server rejects is reported and is not counted as applied.
    """

    if confirm is not True:
        raise MigrationApplyDisabled("management_schema_apply_disabled")
    duplicates = find_management_duplicates(session)
    if duplicates:
        raise MigrationApplyDisabled("management_duplicates_present")
    applied: list[str] = []
    refused: list[str] = []
    for statement in management_schema_statements():
        if ":Note" in statement or ":Chunk" in statement:
            raise MigrationApplyDisabled("retrieval_schema_change_refused")
        name = statement.split()[2]
        try:
            session.run(statement).consume()
        except Exception:
            refused.append(name)
            continue
        applied.append(name)
    return {"applied": applied, "refused": refused}
