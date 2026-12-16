"""Request bodies for the administrator API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)


class DocumentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str | None = None
    type: str
    title: str = ""
    body: str = ""
    source: list[str] = Field(default_factory=list)
    verification_scope: str | None = None
    publication_categories: list[str] = Field(default_factory=list)
    review_status: str | None = "draft"
    visibility: str | None = "public"
    verified: bool | None = False
    approval: str | None = None
    retrieval_policy: str | None = "rag"
    third_party: str | None = None
    sensitive_public: bool | None = None
    disposition: str | None = None
    sensitive_storage_approved: bool = False
    # Version the editor loaded. A newer stored version refuses the save.
    storage_version: int | None = None


class RelationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_id: str
    relation_type: str
    direction: str
    basis: str = ""
    status: str = "source_reviewed"


class OutcomeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    scope: str
    verified: bool = False


class LinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str
    href: str


class ProjectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    title: str
    summary: str = ""
    description: str | None = None
    role: str | None = None
    stage: str | None = None
    document_ids: list[str] = Field(default_factory=list)
    outcomes: list[OutcomeIn] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    image_url: str | None = None
    links: list[LinkIn] = Field(default_factory=list)
    display_order: int = 0
    featured: bool = False


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    publication_categories: list[str] = Field(default_factory=list, max_length=32)
    third_party_confirmed: bool
    disposition: Literal["approve", "hold", "exclude"] | None
    storage_version: int


class PublishBatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_ids: list[str] = Field(min_length=1, max_length=8)


class ProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=160)
    body: str = Field(min_length=1, max_length=8000)
    confirm_reviewed: Literal[True]
    restore_relations: bool = False


class LinkChecksIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm_checks: list[str] = Field(default_factory=list, max_length=16)
