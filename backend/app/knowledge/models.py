"""Canonical knowledge-management models.

These models are the management layer. They are not the HybridRAG ``Note``
and ``Chunk`` records. A project id such as ``PRJ-001-V2`` is a document id,
not ``DocumentRevision.revision``.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.knowledge.hashing import (
    basis_hash,
    content_hash,
    embedding_input_hash,
    metadata_hash,
    metadata_payload,
    normalize_source,
    normalize_text,
)

SCHEMA_VERSION = "1.0"
RAG_EXPORT_SCHEMA_VERSION = "0.3"
_HEX_64 = re.compile(r"^[0-9a-f]{64}$")
_DOCUMENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")

SourceForm = Literal["string", "list", "missing"]
RecordGeneration = Literal["legacy", "hashed"]
VectorReuse = Literal["eligible", "reembed_required", "not_applicable"]
DocumentClassification = Literal[
    "new",
    "matching",
    "metadata_only",
    "content_changed",
    "embedding_input_changed",
    "removed_or_excluded",
    "policy_violation",
    "missing_source",
]
ContentAlignment = Literal[
    "new",
    "matching",
    "metadata_only",
    "content_changed",
    "embedding_input_changed",
    "not_compared",
]


def _hash_field(value: str) -> str:
    if not _HEX_64.match(value):
        raise ValueError("hash_must_be_sha256")
    return value


class KnowledgeDocument(BaseModel):
    """One Obsidian note after parsing. Body text is the original Markdown."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    id: str
    type: str
    title: str
    body: str
    source: list[str] = Field(default_factory=list)
    source_form: SourceForm = "missing"
    visibility: str | None = None
    verified: bool | None = None
    review_status: str | None = None
    approval: str | None = None
    verification_scope: str | None = None
    retrieval_policy: str | None = None
    sensitive_public: bool | None = None
    related: list[str] = Field(default_factory=list)
    links: list[str] = Field(default_factory=list)
    publication_categories: list[str] = Field(default_factory=list)
    third_party: str | None = None
    extra_metadata: dict[str, Any] = Field(default_factory=dict)
    source_path: str = ""
    content_hash: str
    embedding_input_hash: str
    metadata_hash: str

    @field_validator("id")
    @classmethod
    def document_id_is_opaque(cls, value: str) -> str:
        if not _DOCUMENT_ID.match(value):
            raise ValueError("invalid_document_id")
        return value

    @field_validator("content_hash", "embedding_input_hash", "metadata_hash")
    @classmethod
    def hashes_are_sha256(cls, value: str) -> str:
        return _hash_field(value)


class DocumentRelation(BaseModel):
    """One explicit directed relation from YAML ``relations``.

    WikiLinks, ``related``, and filenames are not relations.
    """

    model_config = ConfigDict(extra="forbid")

    source_id: str
    relation_type: str
    target_id: str
    status: str
    basis: str
    basis_hash: str

    @field_validator("source_id", "target_id")
    @classmethod
    def endpoint_id(cls, value: str) -> str:
        if not _DOCUMENT_ID.match(value):
            raise ValueError("invalid_document_id")
        return value

    @field_validator("basis_hash")
    @classmethod
    def basis_hash_is_sha256(cls, value: str) -> str:
        return _hash_field(value)

    @property
    def relation_key(self) -> str:
        return f"{self.source_id}|{self.relation_type}|{self.target_id}"


class DocumentDraft(BaseModel):
    """Unpublished working copy. Draft state is not a published revision."""

    model_config = ConfigDict(extra="forbid")

    draft_id: str
    document_id: str
    base_revision: int | None = None
    body: str
    content_hash: str
    schema_version: str = SCHEMA_VERSION

    @field_validator("content_hash")
    @classmethod
    def content_hash_is_sha256(cls, value: str) -> str:
        return _hash_field(value)


class DocumentRevision(BaseModel):
    """Published revision counter. Independent of schema version and of ids."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    revision: int = Field(ge=1)
    content_hash: str
    embedding_input_hash: str
    schema_version: str = SCHEMA_VERSION
    published: bool = True

    @field_validator("content_hash", "embedding_input_hash")
    @classmethod
    def hashes_are_sha256(cls, value: str) -> str:
        return _hash_field(value)


class PublicationDecision(BaseModel):
    """Administrator-facing publication result.

    A rejected decision does not replace a previously published revision.
    """

    model_config = ConfigDict(extra="forbid")

    document_id: str
    rag_accepted: bool = False
    display_accepted: bool = False
    errors: list[str] = Field(default_factory=list)
    mutates_published_version: bool = False


class ImportFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    document_id: str | None = None
    relation_key: str | None = None
    detail: str | None = None


class ProjectionNote(BaseModel):
    """RAG Note projection used by the dry run. No document body."""

    model_config = ConfigDict(extra="forbid")

    note_id: str
    note_type: str = ""
    content_hash: str | None = None
    metadata_hash: str | None = None
    embedding_input_hash: str | None = None
    chunk_embedding_input_hash: str | None = None
    stored_content_hash: str | None = None
    stored_embedding_input_hash: str | None = None
    chunk_count: int = 0
    embedding_model: str | None = None
    embedding_revision: str | None = None
    embedding_dim: int | None = None
    legacy: bool = True

    @property
    def record_generation(self) -> RecordGeneration:
        if self.stored_content_hash or self.stored_embedding_input_hash:
            return "hashed"
        return "legacy"


class ProjectionRelation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str
    relation_type: str
    target_id: str
    status: str = ""
    basis_hash: str = ""

    @property
    def relation_key(self) -> str:
        return f"{self.source_id}|{self.relation_type}|{self.target_id}"


class ProjectionSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notes: list[ProjectionNote] = Field(default_factory=list)
    relations: list[ProjectionRelation] = Field(default_factory=list)
    chunking_strategy: str | None = None


class PlannedDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    classification: DocumentClassification
    content_alignment: ContentAlignment = "not_compared"
    in_projection: bool = False
    policy_reasons: list[str] = Field(default_factory=list)
    vector_reuse: VectorReuse = "not_applicable"
    vector_reuse_reason: str = ""
    legacy: bool = False
    projection_action: Literal["none", "retain_previous"] = "retain_previous"


class PlannedRelation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relation_key: str
    change: Literal["added", "removed", "changed"]
    policy_reasons: list[str] = Field(default_factory=list)


class MigrationPlan(BaseModel):
    """Dry-run classification. ``writes_executed`` stays 0 in this phase."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    apply_enabled: bool = False
    writes_executed: int = 0
    documents: list[PlannedDocument] = Field(default_factory=list)
    relations: list[PlannedRelation] = Field(default_factory=list)
    policy_violation_ids: list[str] = Field(default_factory=list)
    vector_reuse_eligible_ids: list[str] = Field(default_factory=list)
    reembed_required_ids: list[str] = Field(default_factory=list)

    @field_validator("writes_executed")
    @classmethod
    def dry_run_has_no_writes(cls, value: int) -> int:
        if value != 0:
            raise ValueError("dry_run_must_not_record_writes")
        return value


class MigrationReport(BaseModel):
    """Sanitized migration summary. Document bodies are not included."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    apply_enabled: bool = False
    writes_executed: int = 0
    plan: MigrationPlan
    exclusion_counts: dict[str, int] = Field(default_factory=dict)
    classification_counts: dict[str, int] = Field(default_factory=dict)
    relation_change_counts: dict[str, int] = Field(default_factory=dict)
    unresolved_duplicate_ids: list[str] = Field(default_factory=list)
    unsupported_relation_types: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class BackupManifest(BaseModel):
    """Counts and payload hash for a full property backup. Not hash-only data."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = "knowledge-backup-1"
    purpose: Literal["evaluation_snapshot", "pre_migration"]
    note_count: int
    chunk_count: int
    has_chunk_count: int
    semantic_relation_count: int
    constraint_count: int
    index_count: int
    payload_sha256: str
    payload_bytes: int
    contains_embeddings: bool = True
    contains_note_properties: bool = True

    @field_validator("payload_sha256")
    @classmethod
    def payload_hash_is_sha256(cls, value: str) -> str:
        return _hash_field(value)


def build_knowledge_document(
    *,
    document_id: str,
    document_type: str,
    title: str,
    body: str,
    source: object = None,
    visibility: str | None = None,
    verified: bool | None = None,
    review_status: str | None = None,
    approval: str | None = None,
    verification_scope: str | None = None,
    retrieval_policy: str | None = None,
    sensitive_public: bool | None = None,
    related: list[str] | None = None,
    links: list[str] | None = None,
    publication_categories: list[str] | None = None,
    third_party: str | None = None,
    extra_metadata: dict[str, Any] | None = None,
    source_path: str = "",
) -> KnowledgeDocument:
    items, source_form = normalize_source(source)
    categories = list(publication_categories or [])
    fields = {
        "id": document_id,
        "type": document_type,
        "source": items,
        "source_form": source_form,
        "visibility": visibility,
        "verified": verified,
        "review_status": review_status,
        "approval": approval,
        "verification_scope": verification_scope,
        "retrieval_policy": retrieval_policy,
        "sensitive_public": sensitive_public,
        "related": list(related or []),
        "links": list(links or []),
        "publication_categories": categories,
        "third_party": third_party,
        "extra_metadata": dict(extra_metadata or {}),
    }
    return KnowledgeDocument(
        id=document_id,
        type=document_type,
        title=title,
        body=body,
        source=items,
        source_form=source_form,
        visibility=visibility,
        verified=verified,
        review_status=review_status,
        approval=approval,
        verification_scope=verification_scope,
        retrieval_policy=retrieval_policy,
        sensitive_public=sensitive_public,
        related=list(related or []),
        links=list(links or []),
        publication_categories=categories,
        third_party=third_party,
        extra_metadata=dict(extra_metadata or {}),
        source_path=source_path,
        content_hash=content_hash(title, body),
        embedding_input_hash=embedding_input_hash(title, body),
        metadata_hash=metadata_hash(metadata_payload(fields)),
    )


def build_relation(
    *,
    source_id: str,
    relation_type: str,
    target_id: str,
    status: str,
    basis: str,
) -> DocumentRelation:
    return DocumentRelation(
        source_id=source_id,
        relation_type=relation_type,
        target_id=target_id,
        status=status,
        basis=basis,
        basis_hash=basis_hash(basis),
    )


def build_draft(document: KnowledgeDocument, *, base_revision: int | None = None) -> DocumentDraft:
    return DocumentDraft(
        draft_id=f"draft:{document.id}:{document.content_hash[:12]}",
        document_id=document.id,
        base_revision=base_revision,
        body=document.body,
        content_hash=document.content_hash,
    )


def next_revision(
    document: KnowledgeDocument,
    existing: list[DocumentRevision],
) -> DocumentRevision:
    """Next integer revision. Document ids are never parsed for a version."""
    current = max(
        (item.revision for item in existing if item.document_id == document.id),
        default=0,
    )
    return DocumentRevision(
        document_id=document.id,
        revision=current + 1,
        content_hash=document.content_hash,
        embedding_input_hash=document.embedding_input_hash,
    )


def normalized_title(document: KnowledgeDocument) -> str:
    return normalize_text(document.title)
