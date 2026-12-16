"""Cypher statements used by ``neo4j_persistent``. Each starts with a // tag for query logs."""

_LOAD_DOCUMENTS = """
// source-load-documents
MATCH (d:KnowledgeDocument)
RETURN d.id AS id, d.storage_version AS storage_version, d.state_json AS state_json
ORDER BY d.id
"""

_LOAD_RELATIONS = """
// source-load-relations
MATCH (:KnowledgeDocument)-[r:DOCUMENT_RELATION]->(:KnowledgeDocument)
RETURN r.relation_key AS relation_key, r.layer AS layer, r.payload_json AS payload_json
"""

_LOAD_PROJECTS = """
// source-load-projects
MATCH (p:PortfolioProject)
RETURN p.id AS id, p.storage_version AS storage_version, p.payload_json AS payload_json
"""

_LOAD_EXCLUSIONS = """
// source-load-exclusions
MATCH (s:PortfolioSettings {id: 'source-transfer-exclusions'})
RETURN s.excluded_ids AS excluded_ids
"""

_LOAD_NOTES = """
// source-load-managed-notes
MATCH (n:Note)
WHERE n.managed_publication = true
OPTIONAL MATCH (n)-[:HAS_CHUNK]->(c:Chunk)
RETURN n.id AS id, n.title AS title, n.embedding_input_hash AS embedding_input_hash,
       c.id AS chunk_id, c.text AS text, c.embedding AS embedding,
       c.embedding_model AS embedding_model, c.embedding_revision AS embedding_revision,
       c.embedding_input_hash AS chunk_hash
"""

_LOAD_SEMANTIC = """
// source-load-managed-semantic
MATCH (a:Note)-[r]->(b:Note)
WHERE a.managed_publication = true AND b.managed_publication = true
  AND r.managed_publication = true AND type(r) <> 'HAS_CHUNK'
RETURN a.id AS source_id, b.id AS target_id, type(r) AS relation_type, r.relation_key AS relation_key
"""

_DOCUMENT_FIELDS = """
SET d.storage_version = coalesce($expected, 0) + 1,
    d.type = $type,
    d.title = $title,
    d.body = $body,
    d.content_hash = $content_hash,
    d.embedding_input_hash = $embedding_input_hash,
    d.metadata_hash = $metadata_hash,
    d.schema_version = $schema_version,
    d.visibility = $visibility,
    d.review_status = $review_status,
    d.retrieval_policy = $retrieval_policy,
    d.approval = $approval,
    d.disposition = $disposition,
    d.publication_applied = $publication_applied,
    d.legacy_approval = $legacy_approval,
    d.admin_publication_approval = $admin_publication_approval,
    d.state_json = $state_json
"""

# A concurrent create of the same id fails on the uniqueness constraint.
_CREATE_DOCUMENT = (
    """
// source-save-document
CREATE (d:KnowledgeDocument {id: $id})
"""
    + _DOCUMENT_FIELDS
    + "RETURN d.id AS id, d.storage_version AS storage_version"
)

# Writing ``_lock`` takes the node lock. The version is read after that.
_UPDATE_DOCUMENT = (
    """
// source-save-document
MATCH (d:KnowledgeDocument {id: $id})
SET d._lock = true
WITH d
WHERE d.storage_version = $expected
"""
    + _DOCUMENT_FIELDS
    + "REMOVE d._lock\nRETURN d.id AS id, d.storage_version AS storage_version"
)

_DELETE_RELATIONS = """
// source-delete-document-relations
MATCH (s:KnowledgeDocument)-[r:DOCUMENT_RELATION]->(t:KnowledgeDocument)
WHERE s.id = $id OR t.id = $id
DELETE r
"""

_SAVE_RELATION = """
// source-save-relation
MATCH (s:KnowledgeDocument {id: $source_id})
MATCH (t:KnowledgeDocument {id: $target_id})
MERGE (s)-[r:DOCUMENT_RELATION {relation_key: $relation_key}]->(t)
SET r.layer = $layer,
    r.relation_type = $relation_type,
    r.status = $status,
    r.basis = $basis,
    r.basis_hash = $basis_hash,
    r.payload_json = $payload_json
"""

_CREATE_PROJECT = """
// source-save-project
CREATE (p:PortfolioProject {id: $id})
SET p.storage_version = 1, p.payload_json = $payload_json
RETURN p.id AS id
"""

_UPDATE_PROJECT = """
// source-save-project
MATCH (p:PortfolioProject {id: $id})
SET p._lock = true
WITH p
WHERE p.storage_version = $expected
SET p.storage_version = $expected + 1, p.payload_json = $payload_json
REMOVE p._lock
RETURN p.id AS id
"""

_SAVE_EXCLUSIONS = """
// source-save-exclusions
MERGE (s:PortfolioSettings {id: 'source-transfer-exclusions'})
SET s.excluded_ids = $excluded_ids
"""

_NOTE_GUARD = """
// source-read-note-guard
MATCH (n:Note {id: $id})
RETURN n.managed_publication AS managed
"""

_LOAD_LEGACY_NOTE = """
// source-load-legacy-note
MATCH (n:Note {id: $id})
OPTIONAL MATCH (n)-[:HAS_CHUNK]->(c:Chunk)
RETURN n.id AS note_id,
       coalesce(n.managed_publication, false) AS managed,
       n.title AS title,
       c.id AS chunk_id,
       c.text AS text,
       c.embedding AS embedding,
       c.embedding_model AS embedding_model,
       c.embedding_revision AS embedding_revision,
       c.embedding_input_hash AS embedding_input_hash
"""

_LOAD_LEGACY_SEMANTIC = """
// source-load-legacy-semantic
MATCH (a:Note)-[r]->(b:Note)
WHERE a.id = $id OR b.id = $id
RETURN a.id AS source_id, b.id AS target_id, type(r) AS relation_type
"""

_LOAD_NOTE_IDS = """
// source-load-note-ids
MATCH (n:Note)
RETURN n.id AS id
"""

_ADOPT_NOTE = """
// source-adopt-managed-note
MATCH (n:Note {id: $id})
SET n.managed_publication = true,
    n.embedding_input_hash = $embedding_input_hash
"""

_ADOPT_CHUNK = """
// source-adopt-managed-chunk
MATCH (:Note {id: $id})-[:HAS_CHUNK]->(c:Chunk)
SET c.managed_publication = true,
    c.embedding_input_hash = $embedding_input_hash
"""

_MERGE_NOTE = """
// source-merge-managed-note
MERGE (n:Note {id: $id})
SET n.managed_publication = true,
    n.type = $type,
    n.title = $title,
    n.text = $text,
    n.source = $source,
    n.verification_scope = $verification_scope,
    n.visibility = $visibility,
    n.verified = $verified,
    n.embedding_model = $embedding_model,
    n.embedding_revision = $embedding_revision,
    n.embedding_input_hash = $embedding_input_hash
"""

_MERGE_CHUNK = """
// source-merge-managed-chunk
MERGE (c:Chunk {id: $chunk_id})
SET c.note_id = $id,
    c.text = $text,
    c.embedding = $embedding,
    c.embedding_model = $embedding_model,
    c.embedding_revision = $embedding_revision,
    c.embedding_input_hash = $embedding_input_hash,
    c.chunk_index = 0,
    c.managed_publication = true
WITH c
MATCH (n:Note {id: $id})
WHERE n.managed_publication = true
MERGE (n)-[:HAS_CHUNK]->(c)
"""

_DELETE_STALE_CHUNKS = """
// source-delete-stale-managed-chunks
MATCH (n:Note {id: $id})-[:HAS_CHUNK]->(c:Chunk)
WHERE n.managed_publication = true AND c.id <> $keep_id
DETACH DELETE c
"""

_REMOVE_NOTE = """
// source-remove-managed-search
MATCH (n:Note {id: $id})
WHERE n.managed_publication = true
OPTIONAL MATCH (n)-[h:HAS_CHUNK]->(c:Chunk)
DELETE h
WITH n, collect(c) AS chunks
FOREACH (chunk IN chunks | DETACH DELETE chunk)
WITH DISTINCT n
DETACH DELETE n
"""

_DELETE_SEMANTIC = """
// source-delete-managed-semantic
MATCH (a:Note)-[r]->(b:Note)
WHERE a.managed_publication = true AND b.managed_publication = true
  AND r.managed_publication = true AND type(r) <> 'HAS_CHUNK'
  AND (a.id = $id OR b.id = $id)
DELETE r
"""

_MARK_RECOVERY = """
// source-mark-recovery
MATCH (d:KnowledgeDocument {id: $id})
WHERE d.storage_version = $expected
SET d.recovery_status = $status
RETURN d.id AS id
"""
