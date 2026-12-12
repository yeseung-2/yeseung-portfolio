from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

ChunkStrategyName = Literal[
    "structure",
    "markdown_headings",
    "recursive_128_20",
    "recursive_256_40",
]


class NoteRecord(BaseModel):
    id: str
    type: str
    title: str
    source: list[str]
    visibility: str
    verified: bool
    verification_scope: str
    text: str
    source_path: str

    @field_validator("source", mode="before")
    @classmethod
    def normalize_source(cls, value: object) -> list[str]:
        if isinstance(value, str):
            return [value.strip()] if value.strip() else []
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        raise TypeError("source must be a string or list of strings")


class RelationRecord(BaseModel):
    source_id: str
    type: str
    target_id: str
    status: str
    basis: str


class RagDocument(BaseModel):
    schema_version: str
    notes: list[NoteRecord]
    relations: list[RelationRecord]


class ChunkRecord(BaseModel):
    id: str
    note_id: str
    text: str
    chunk_index: int
    title: str = ""


class ValidationReport(BaseModel):
    ok: bool = True
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    pii_findings: list[str] = Field(default_factory=list)
    excluded_note_ids: list[str] = Field(default_factory=list)
    excluded_relation_keys: list[str] = Field(default_factory=list)
    eligible_note_ids: list[str] = Field(default_factory=list)
    eligible_relation_ids: list[str] = Field(default_factory=list)
    isolated_note_ids: list[str] = Field(default_factory=list)