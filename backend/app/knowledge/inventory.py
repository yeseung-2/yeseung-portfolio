"""Read-only inventory of the existing RAG projection.

Queries run through ``execute_read``. Document text is hashed and scanned
inside this module and is not copied onto the returned report.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.embedding import EMBEDDING_DIM, MODEL_ID
from app.ingestion.pii import scan_restricted_knowledge_text
from app.ingestion.schema_allowlist import ALLOWED_RELATION_TYPES, SYSTEM_RELATION_TYPES
from app.knowledge.cypher_guard import run_read
from app.knowledge.hashing import (
    basis_hash,
    content_hash,
    embedding_input_hash,
    hash_precomposed_embedding_input,
    metadata_hash,
    metadata_payload,
    normalize_source,
    sha256_text,
)
from app.knowledge.models import ProjectionNote, ProjectionRelation, ProjectionSnapshot
from app.knowledge.schema import MANAGEMENT_RELATIONSHIP

_SUPPORTED_RELATIONSHIPS = ALLOWED_RELATION_TYPES | SYSTEM_RELATION_TYPES | {MANAGEMENT_RELATIONSHIP}


class PrivacyFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    document_type: str = ""
    findings: list[str] = Field(default_factory=list)


class SchemaObject(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    object_type: str = ""
    entity_type: str = ""
    labels: list[str] = Field(default_factory=list)
    properties: list[str] = Field(default_factory=list)
    state: str = ""
    vector_dimensions: int | None = None


class InventoryReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connected: bool = False
    labels: list[str] = Field(default_factory=list)
    note_count: int = 0
    chunk_count: int = 0
    semantic_relation_count: int = 0
    has_chunk_count: int = 0
    document_ids: list[str] = Field(default_factory=list)
    duplicate_note_ids: list[str] = Field(default_factory=list)
    duplicate_chunk_ids: list[str] = Field(default_factory=list)
    orphan_chunk_ids: list[str] = Field(default_factory=list)
    notes_without_chunks: list[str] = Field(default_factory=list)
    relationship_type_counts: dict[str, int] = Field(default_factory=dict)
    unsupported_relationship_types: list[str] = Field(default_factory=list)
    publication_property_counts: dict[str, int] = Field(default_factory=dict)
    vector_min_dim: int | None = None
    vector_max_dim: int | None = None
    embedding_model_counts: dict[str, int] = Field(default_factory=dict)
    embedding_revision_counts: dict[str, int] = Field(default_factory=dict)
    constraints: list[SchemaObject] = Field(default_factory=list)
    indexes: list[SchemaObject] = Field(default_factory=list)
    privacy_findings: list[PrivacyFinding] = Field(default_factory=list)
    projection_loaded: bool = False
    errors: list[str] = Field(default_factory=list)
    expected_embedding_model: str = MODEL_ID
    expected_embedding_dim: int = EMBEDDING_DIM


def redact_revision(value: object) -> str | None:
    if value is None:
        return None
    text = str(value)
    if text.startswith("/") or "Users" in text or "\\" in text or len(text) > 160:
        return "redacted:" + sha256_text(text)[:16]
    return text


def _rows(session, query: str, errors: list[str], code: str) -> list[dict[str, Any]]:
    try:
        return run_read(session, query)
    except Exception as exc:
        errors.append(f"{code}:{type(exc).__name__}")
        return []


def _count(rows: list[dict[str, Any]], key: str = "c") -> int:
    if not rows:
        return 0
    value = rows[0].get(key, 0)
    return int(value or 0)


def _labels_of(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(item) for item in value]
    return [str(value)]


def _schema_object(row: dict[str, Any]) -> SchemaObject:
    options = row.get("options") if isinstance(row.get("options"), dict) else {}
    config = options.get("indexConfig") if isinstance(options, dict) else {}
    dimensions = None
    if isinstance(config, dict):
        raw_dim = config.get("vector.dimensions")
        if isinstance(raw_dim, int):
            dimensions = raw_dim
    properties = row.get("properties") or []
    return SchemaObject(
        name=str(row.get("name") or ""),
        object_type=str(row.get("type") or ""),
        entity_type=str(row.get("entityType") or ""),
        labels=_labels_of(row.get("labelsOrTypes")),
        properties=[str(item) for item in properties] if isinstance(properties, list) else [],
        state=str(row.get("state") or ""),
        vector_dimensions=dimensions,
    )


def _coerce_source(value: object) -> object:
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    try:
        return [str(item) for item in list(value)]  # type: ignore[arg-type]
    except TypeError:
        return None


def _projection_from_rows(rows: list[dict[str, Any]]) -> tuple[list[ProjectionNote], list[PrivacyFinding]]:
    notes: list[ProjectionNote] = []
    findings: list[PrivacyFinding] = []
    for row in rows:
        note_id = str(row.get("id") or "")
        if not note_id:
            continue
        title = str(row.get("title") or "")
        text = str(row.get("text") or "")
        note_type = str(row.get("type") or "")
        verified = row.get("verified")
        verified_bool = bool(verified) if isinstance(verified, bool) else None
        scope = row.get("verification_scope")
        scope_text = scope if isinstance(scope, str) else None
        try:
            source_items, source_form = normalize_source(_coerce_source(row.get("source")))
        except TypeError:
            source_items, source_form = [], "missing"
        fields = {
            "id": note_id,
            "type": note_type,
            "source": source_items,
            "source_form": source_form if source_items or source_form == "list" else source_form,
            "visibility": row.get("visibility"),
            "verified": verified_bool,
            "review_status": row.get("review_status"),
            "approval": row.get("approval"),
            "verification_scope": scope_text,
            "retrieval_policy": row.get("retrieval_policy"),
            "sensitive_public": None,
            "related": [],
            "links": [],
            "publication_categories": [],
            "third_party": None,
            "extra_metadata": {},
        }
        chunks = row.get("chunks") or []
        chunk_texts = []
        models: list[str] = []
        revisions: list[str] = []
        dims: list[int] = []
        if isinstance(chunks, list):
            ordered = sorted(
                (item for item in chunks if isinstance(item, dict) and item.get("text") is not None),
                key=lambda item: item.get("index") if isinstance(item.get("index"), int) else 0,
            )
            for item in ordered:
                chunk_texts.append(str(item.get("text") or ""))
                if item.get("model"):
                    models.append(str(item["model"]))
                if item.get("revision"):
                    revisions.append(str(item["revision"]))
                if isinstance(item.get("dim"), int):
                    dims.append(item["dim"])
        chunk_hash = None
        if len(chunk_texts) == 1:
            chunk_hash = hash_precomposed_embedding_input(chunk_texts[0])
        stored_content = row.get("stored_content_hash")
        stored_embedding = row.get("stored_embedding_input_hash")
        scanned = "\n".join([title, text, scope_text or "", *chunk_texts])
        codes: list[str] = []
        for finding in scan_restricted_knowledge_text(scanned, context=f"note:{note_id}"):
            code = finding.rsplit(":", 1)[-1]
            if code not in codes:
                codes.append(code)
        if codes:
            findings.append(
                PrivacyFinding(document_id=note_id, document_type=note_type, findings=codes)
            )
        notes.append(
            ProjectionNote(
                note_id=note_id,
                note_type=note_type,
                content_hash=content_hash(title, text),
                metadata_hash=metadata_hash(metadata_payload(fields)),
                embedding_input_hash=embedding_input_hash(title, text),
                chunk_embedding_input_hash=chunk_hash,
                stored_content_hash=str(stored_content) if isinstance(stored_content, str) else None,
                stored_embedding_input_hash=(
                    str(stored_embedding) if isinstance(stored_embedding, str) else None
                ),
                chunk_count=len(chunk_texts),
                embedding_model=models[0] if models else None,
                embedding_revision=redact_revision(revisions[0]) if revisions else None,
                embedding_dim=dims[0] if dims else None,
                legacy=not (isinstance(stored_content, str) or isinstance(stored_embedding, str)),
            )
        )
    notes.sort(key=lambda item: item.note_id)
    findings.sort(key=lambda item: item.document_id)
    return notes, findings


def collect_inventory(session) -> tuple[InventoryReport, ProjectionSnapshot]:
    errors: list[str] = []
    report = InventoryReport(connected=True, errors=errors)

    label_rows = _rows(session, "CALL db.labels() YIELD label RETURN label ORDER BY label", errors, "labels")
    report.labels = sorted({str(row["label"]) for row in label_rows if row.get("label")})

    report.note_count = _count(
        _rows(session, "MATCH (n:Note) RETURN count(n) AS c", errors, "note_count")
    )
    report.chunk_count = _count(
        _rows(session, "MATCH (c:Chunk) RETURN count(c) AS c", errors, "chunk_count")
    )
    report.has_chunk_count = _count(
        _rows(session, "MATCH ()-[r:HAS_CHUNK]->() RETURN count(r) AS c", errors, "has_chunk_count")
    )
    report.semantic_relation_count = _count(
        _rows(
            session,
            "MATCH ()-[r]->() WHERE type(r) <> 'HAS_CHUNK' RETURN count(r) AS c",
            errors,
            "semantic_count",
        )
    )

    id_rows = _rows(
        session,
        "MATCH (n:Note) RETURN n.id AS id ORDER BY id",
        errors,
        "document_ids",
    )
    report.document_ids = [str(row["id"]) for row in id_rows if row.get("id")]

    duplicate_notes = _rows(
        session,
        "MATCH (n:Note) WITH n.id AS id, count(*) AS c WHERE c > 1 RETURN id ORDER BY id",
        errors,
        "duplicate_notes",
    )
    report.duplicate_note_ids = [str(row["id"]) for row in duplicate_notes if row.get("id")]
    duplicate_chunks = _rows(
        session,
        "MATCH (c:Chunk) WITH c.id AS id, count(*) AS c WHERE c > 1 RETURN id ORDER BY id",
        errors,
        "duplicate_chunks",
    )
    report.duplicate_chunk_ids = [str(row["id"]) for row in duplicate_chunks if row.get("id")]

    orphans = _rows(
        session,
        """
        MATCH (c:Chunk)
        OPTIONAL MATCH (n:Note {id: c.note_id})
        WITH c, n
        WHERE n IS NULL
        RETURN c.id AS id
        ORDER BY id
        """,
        errors,
        "orphan_chunks",
    )
    report.orphan_chunk_ids = [str(row["id"]) for row in orphans if row.get("id")]
    missing_chunks = _rows(
        session,
        """
        MATCH (n:Note)
        WHERE NOT (n)-[:HAS_CHUNK]->(:Chunk)
        RETURN n.id AS id
        ORDER BY id
        """,
        errors,
        "notes_without_chunks",
    )
    report.notes_without_chunks = [str(row["id"]) for row in missing_chunks if row.get("id")]

    rel_rows = _rows(
        session,
        "MATCH ()-[r]->() RETURN type(r) AS rel_type, count(r) AS c ORDER BY rel_type",
        errors,
        "relationship_types",
    )
    counts: dict[str, int] = {}
    for row in rel_rows:
        rel_type = str(row.get("rel_type") or "")
        if rel_type:
            counts[rel_type] = int(row.get("c") or 0)
    report.relationship_type_counts = dict(sorted(counts.items()))
    report.unsupported_relationship_types = sorted(
        rel_type for rel_type in counts if rel_type not in _SUPPORTED_RELATIONSHIPS
    )

    property_rows = _rows(
        session,
        """
        MATCH (n:Note)
        RETURN count(n) AS notes,
               count(n.visibility) AS visibility,
               count(n.verified) AS verified,
               count(n.approval) AS approval,
               count(n.retrieval_policy) AS retrieval_policy,
               count(n.status) AS review_status,
               count(n.verification_scope) AS verification_scope,
               count(n.content_hash) AS stored_content_hash,
               count(n.embedding_input_hash) AS stored_embedding_input_hash,
               count(n.kb_version) AS kb_version
        """,
        errors,
        "publication_properties",
    )
    if property_rows:
        report.publication_property_counts = {
            key: int(value or 0)
            for key, value in property_rows[0].items()
            if key != "notes"
        }
        report.publication_property_counts["notes"] = int(property_rows[0].get("notes") or 0)

    vector_rows = _rows(
        session,
        """
        MATCH (c:Chunk)
        RETURN count(c) AS chunks,
               count(c.embedding) AS with_embedding,
               min(size(c.embedding)) AS min_dim,
               max(size(c.embedding)) AS max_dim
        """,
        errors,
        "vector_summary",
    )
    if vector_rows:
        report.vector_min_dim = vector_rows[0].get("min_dim")
        report.vector_max_dim = vector_rows[0].get("max_dim")

    model_rows = _rows(
        session,
        """
        MATCH (c:Chunk)
        RETURN c.embedding_model AS model, c.embedding_revision AS revision, count(*) AS c
        """,
        errors,
        "embedding_metadata",
    )
    model_counts: dict[str, int] = {}
    revision_counts: dict[str, int] = {}
    for row in model_rows:
        model = str(row.get("model") or "")
        if model:
            model_counts[model] = model_counts.get(model, 0) + int(row.get("c") or 0)
        revision = redact_revision(row.get("revision"))
        if revision:
            revision_counts[revision] = revision_counts.get(revision, 0) + int(row.get("c") or 0)
    report.embedding_model_counts = dict(sorted(model_counts.items()))
    report.embedding_revision_counts = dict(sorted(revision_counts.items()))

    constraint_rows = _rows(
        session,
        "SHOW CONSTRAINTS YIELD name, type, entityType, labelsOrTypes, properties "
        "RETURN name, type, entityType, labelsOrTypes, properties ORDER BY name",
        errors,
        "constraints",
    )
    report.constraints = [_schema_object(row) for row in constraint_rows if row.get("name")]
    index_rows = _rows(
        session,
        "SHOW INDEXES YIELD name, type, entityType, labelsOrTypes, properties, state, options "
        "RETURN name, type, entityType, labelsOrTypes, properties, state, options ORDER BY name",
        errors,
        "indexes",
    )
    report.indexes = [_schema_object(row) for row in index_rows if row.get("name")]

    projection_rows = _rows(
        session,
        """
        MATCH (n:Note)
        OPTIONAL MATCH (n)-[:HAS_CHUNK]->(c:Chunk)
        RETURN n.id AS id,
               n.type AS type,
               n.title AS title,
               n.text AS text,
               n.visibility AS visibility,
               n.verified AS verified,
               n.source AS source,
               n.verification_scope AS verification_scope,
               n.approval AS approval,
               n.retrieval_policy AS retrieval_policy,
               n.status AS review_status,
               n.content_hash AS stored_content_hash,
               n.embedding_input_hash AS stored_embedding_input_hash,
               collect({
                 text: c.text,
                 model: c.embedding_model,
                 revision: c.embedding_revision,
                 dim: size(c.embedding),
                 index: c.chunk_index
               }) AS chunks
        ORDER BY id
        """,
        errors,
        "projection",
    )
    notes, privacy = _projection_from_rows(projection_rows)
    report.privacy_findings = privacy
    report.projection_loaded = "projection:" not in " ".join(errors) and bool(notes or report.note_count == 0)

    relation_rows = _rows(
        session,
        """
        MATCH (a:Note)-[r]->(b:Note)
        WHERE type(r) <> 'HAS_CHUNK'
        RETURN a.id AS source_id, type(r) AS relation_type, b.id AS target_id,
               r.status AS status, r.basis AS basis
        ORDER BY source_id, relation_type, target_id
        """,
        errors,
        "projection_relations",
    )
    relations: list[ProjectionRelation] = []
    for row in relation_rows:
        source_id = str(row.get("source_id") or "")
        target_id = str(row.get("target_id") or "")
        relation_type = str(row.get("relation_type") or "")
        if not source_id or not target_id or not relation_type:
            continue
        relations.append(
            ProjectionRelation(
                source_id=source_id,
                relation_type=relation_type,
                target_id=target_id,
                status=str(row.get("status") or ""),
                basis_hash=basis_hash(str(row.get("basis") or "")),
            )
        )

    snapshot = ProjectionSnapshot(
        notes=notes,
        relations=relations,
        chunking_strategy="structure" if notes and all(note.chunk_count == 1 for note in notes) else None,
    )
    report.errors = errors
    report.expected_embedding_model = MODEL_ID
    report.expected_embedding_dim = EMBEDDING_DIM
    return report, snapshot
