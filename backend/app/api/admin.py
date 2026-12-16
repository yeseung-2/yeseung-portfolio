"""Authenticated administrator API.

Page URLs are not the access control. Mutations require the session cookie
and a CSRF header. Memory is used only when the source backend is memory.
Operational Neo4j mode fails when the database is unavailable.
"""

from __future__ import annotations

import os
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from app.config import get_settings
from pydantic import BaseModel, ConfigDict, Field

from app.admin.sessions import (
    ADMIN_COOKIE,
    AuthNotConfigured,
    LoginLocked,
    cookie_samesite,
    cookie_secure,
    credentials_match,
    csrf_matches,
    issue_session,
    login_limiter,
    read_token,
    revoke_token,
    session_ttl,
)
from app.api.local_review import local_admin_enabled
from app.ingestion.schema_allowlist import ALLOWED_NOTE_TYPES, MANAGEMENT_RELATION_TYPES
from app.knowledge.models import DocumentRelation
from app.knowledge.profile_recovery import PROFILE_ID, load_candidate, restricted_codes
from app.knowledge.source_store import (
    CACHE_LIMIT,
    SourceStorageError,
    get_source_repository,
    stand_in_embedder,
)
from app.knowledge.source_transfer import build_source_transfer_plan
from app.rate_limit import client_host

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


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


def _repository():
    repository = get_source_repository()
    if getattr(repository, "available", True) is False:
        raise HTTPException(status_code=503, detail="neo4j_unavailable")
    return repository


def _storage(exc: SourceStorageError) -> HTTPException:
    if exc.code == "existing_retrieval_note_protected" and exc.details:
        return HTTPException(status_code=409, detail={"code": exc.code, "reasons": exc.details})
    if exc.code in {
        "neo4j_unavailable",
        "embedding_weights_unavailable",
        "embedding_revision_mismatch",
        "stand_in_embedding_blocked",
    }:
        return HTTPException(status_code=503, detail=exc.code)
    if exc.code == "link_verification_failed":
        return HTTPException(status_code=409, detail={"code": exc.code, "reasons": exc.details})
    if exc.code in {
        "document_not_published",
        "document_id_taken",
        "duplicate_relation",
        "publish_in_progress",
        "publish_verification_failed",
        "publish_committed_verification_failed",
        "version_conflict",
        "recovery_version_conflict",
        "existing_retrieval_note_protected",
    }:
        return HTTPException(status_code=409, detail=exc.code)
    return HTTPException(status_code=422, detail=exc.code)


def _publish_embedding(repository):
    if getattr(repository, "persistence", "memory") != "neo4j":
        return (
            stand_in_embedder,
            repository.embedding_model,
            repository.embedding_revision,
            repository.expected_dim,
            False,
        )
    from app.knowledge.operational_embedding import require_bge_m3_embedder

    embedder, revision = require_bge_m3_embedder()
    return embedder, "BAAI/bge-m3", revision, 1024, True


def _session(request: Request):
    token = request.cookies.get(ADMIN_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="admin_auth_required")
    session = read_token(token)
    if session is None:
        raise HTTPException(status_code=401, detail="admin_session_expired")
    return session


def require_admin(request: Request):
    session = _session(request)
    if request.method not in {"GET", "HEAD"}:
        if not csrf_matches(session, request.headers.get("x-csrf-token")):
            raise HTTPException(status_code=403, detail="csrf_failed")
    return session


def _set_session_cookie(response: Response, request: Request, token: str) -> None:
    response.set_cookie(
        key=ADMIN_COOKIE,
        value=token,
        httponly=True,
        secure=cookie_secure(request.url.scheme),
        samesite=cookie_samesite(),
        max_age=session_ttl(),
        path="/",
    )


@router.get("/session")
def session_status(request: Request) -> dict:
    token = request.cookies.get(ADMIN_COOKIE)
    session = read_token(token) if token else None
    if session is None:
        return {"authenticated": False}
    return {"authenticated": True, "expires_at": session.expires_at, "csrf_token": session.csrf}


@router.post("/session")
def login(payload: LoginIn, request: Request, response: Response) -> dict:
    host = client_host(request)
    try:
        login_limiter.check(host)
    except LoginLocked as exc:
        raise HTTPException(status_code=429, detail="login_locked") from exc
    try:
        matched = credentials_match(payload.username, payload.password)
    except AuthNotConfigured as exc:
        raise HTTPException(status_code=503, detail="auth_not_configured") from exc
    if not matched:
        login_limiter.record_failure(host)
        raise HTTPException(status_code=401, detail="login_failed")
    login_limiter.record_success(host)
    try:
        issued = issue_session()
    except AuthNotConfigured as exc:
        raise HTTPException(status_code=503, detail="auth_not_configured") from exc
    _set_session_cookie(response, request, issued.token)
    return {"authenticated": True, "expires_at": issued.expires_at, "csrf_token": issued.csrf}


@router.delete("/session")
def logout(request: Request, response: Response) -> dict:
    require_admin(request)
    token = request.cookies.get(ADMIN_COOKIE) or ""
    revoke_token(token)
    response.delete_cookie(ADMIN_COOKIE, path="/", samesite=cookie_samesite(), secure=cookie_secure(request.url.scheme))
    return {"authenticated": False}


@router.get("/meta")
def meta(request: Request) -> dict:
    require_admin(request)
    repository = _repository()
    categories = []
    if repository.policy:
        categories = list(repository.policy.get("approved_categories") or [])
    return {
        "document_types": sorted(ALLOWED_NOTE_TYPES),
        "relation_types": sorted(MANAGEMENT_RELATION_TYPES),
        "approved_categories": categories,
        "persistence": getattr(repository, "persistence", "memory"),
        "runtime": os.environ.get("KNOWLEDGE_RUNTIME") or "development",
        "local_admin_enabled": local_admin_enabled(),
        "live_neo4j_writes": getattr(repository, "persistence", "memory") == "neo4j",
        "image_upload": False,
        "weights_loaded": False,
        "stand_in_embeddings": getattr(repository, "persistence", "memory") != "neo4j",
        "login_limit_scope": "process_local",
        "login_limit_resets_on_restart": True,
        "session_revocation_scope": "process_local",
        "cache_limit": CACHE_LIMIT,
    }


@router.get("/knowledge")
def list_knowledge(request: Request, q: str = "", type: str | None = None) -> dict:
    require_admin(request)
    documents = _repository().list_documents(query=q, document_type=type)
    return {"documents": documents, "count": len(documents)}


@router.post("/knowledge")
def create_knowledge(payload: DocumentIn, request: Request) -> dict:
    require_admin(request)
    try:
        return _repository().create_document(
            payload.model_dump(),
            sensitive_storage_approved=payload.sensitive_storage_approved,
        )
    except SourceStorageError as exc:
        raise _storage(exc) from exc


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


# These paths sit above ``/knowledge/{document_id}`` so they are not read as ids.
@router.get("/knowledge/review")
def review_list(request: Request) -> dict:
    require_admin(request)
    return {"documents": _repository().review_rows()}


@router.put("/knowledge/{document_id}/review")
def save_review(document_id: str, payload: ReviewIn, request: Request) -> dict:
    """Record one review decision. Does not publish."""
    require_admin(request)
    repository = _repository()
    approved = set((repository.policy or {}).get("approved_categories") or [])
    if not set(payload.publication_categories) <= approved:
        raise HTTPException(status_code=422, detail="category_not_approved")
    try:
        return repository.save_review(document_id, payload.model_dump())
    except KeyError:
        raise HTTPException(status_code=404, detail="document_not_found") from None
    except SourceStorageError as exc:
        raise _storage(exc) from exc


@router.post("/knowledge/publish-batch")
def publish_batch(payload: PublishBatchIn, request: Request) -> dict:
    """Publish a small group of approved documents. The studio sends groups in turn."""
    require_admin(request)
    repository = _repository()
    try:
        if getattr(repository, "persistence", "memory") == "neo4j":
            from app.knowledge.operational_embedding import require_bge_m3_batch_embedder

            embed_many, revision = require_bge_m3_batch_embedder()
            options = {"embedding_model": "BAAI/bge-m3", "embedding_revision": revision, "expected_dim": 1024}
        else:
            embed_many = lambda texts: [stand_in_embedder(text) for text in texts]  # noqa: E731
            options = {
                "embedding_model": repository.embedding_model,
                "embedding_revision": repository.embedding_revision,
                "expected_dim": repository.expected_dim,
            }
        return {"results": repository.publish_batch(payload.document_ids, embed_many=embed_many, **options)}
    except SourceStorageError as exc:
        raise _storage(exc) from exc


@router.get("/profile-recovery")
def profile_candidate(request: Request) -> dict:
    """Sanitized PRO-001 candidate. Reads a prepared file, not the vault."""
    require_admin(request)
    candidate = load_candidate()
    saved = any(item["id"] == PROFILE_ID for item in _repository().list_documents(query=PROFILE_ID))
    if candidate is None:
        return {"candidate": None, "saved": saved}
    visible = {key: value for key, value in candidate.items() if key != "relations"}
    visible["relations"] = [
        {key: item[key] for key in ("source_id", "relation_type", "target_id", "status")}
        for item in candidate["relations"]
    ]
    return {"candidate": visible, "saved": saved}


@router.post("/profile-recovery")
def save_profile(payload: ProfileIn, request: Request) -> dict:
    """Store the reviewed text as a display-only draft. Does not publish."""
    require_admin(request)
    candidate = load_candidate()
    if candidate is None:
        raise HTTPException(status_code=404, detail="profile_candidate_missing")
    codes = restricted_codes(payload.title, payload.body)
    if codes:
        raise HTTPException(status_code=422, detail={"code": "restricted_content", "reasons": codes})
    relations = [DocumentRelation.model_validate(item) for item in candidate["relations"]]
    try:
        return _repository().restore_profile(
            {
                "id": PROFILE_ID,
                "type": "profile",
                "title": payload.title,
                "body": payload.body,
                "source": candidate["source"],
                "verification_scope": candidate["verification_scope"] or None,
                "visibility": "public",
                "verified": True,
                "review_status": "source_reviewed",
                "approval": candidate["legacy_approval"],
                "retrieval_policy": "display_only",
                "disposition": None,
            },
            relations if payload.restore_relations else [],
        )
    except SourceStorageError as exc:
        raise _storage(exc) from exc


@router.get("/knowledge/{document_id}")
def get_knowledge(document_id: str, request: Request) -> dict:
    require_admin(request)
    try:
        return _repository().get_document(document_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="document_not_found") from None


@router.put("/knowledge/{document_id}")
def save_knowledge(document_id: str, payload: DocumentIn, request: Request) -> dict:
    require_admin(request)
    try:
        return _repository().save_draft(
            document_id,
            payload.model_dump(),
            sensitive_storage_approved=payload.sensitive_storage_approved,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="document_not_found") from None
    except SourceStorageError as exc:
        raise _storage(exc) from exc


@router.get("/knowledge/{document_id}/history")
def knowledge_history(document_id: str, request: Request) -> dict:
    require_admin(request)
    try:
        return {"history": _repository().history_for(document_id)}
    except KeyError:
        raise HTTPException(status_code=404, detail="document_not_found") from None


@router.get("/knowledge/{document_id}/revisions")
def knowledge_revisions(document_id: str, request: Request) -> dict:
    require_admin(request)
    try:
        return {"revisions": _repository().revisions_for(document_id)}
    except KeyError:
        raise HTTPException(status_code=404, detail="document_not_found") from None


@router.post("/knowledge/{document_id}/validate")
def validate_knowledge(document_id: str, request: Request) -> dict:
    require_admin(request)
    try:
        return _repository().validate_publication(document_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="document_not_found") from None


class LinkChecksIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm_checks: list[str] = Field(default_factory=list, max_length=16)


@router.get("/knowledge/{document_id}/link-retrieval")
def assess_retrieval(document_id: str, request: Request) -> dict:
    """Compare one document with its existing note. Reads only."""
    require_admin(request)
    try:
        return _repository().assess_existing_retrieval(document_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="document_not_found") from None
    except SourceStorageError as exc:
        raise _storage(exc) from exc


@router.post("/knowledge/{document_id}/link-retrieval")
def link_retrieval(document_id: str, payload: LinkChecksIn, request: Request) -> dict:
    """Transfer one existing note. This does not publish the document."""
    require_admin(request)
    try:
        return _repository().link_existing_retrieval(document_id, confirm_checks=payload.confirm_checks)
    except KeyError:
        raise HTTPException(status_code=404, detail="document_not_found") from None
    except SourceStorageError as exc:
        raise _storage(exc) from exc


@router.post("/knowledge/{document_id}/publish")
def publish_knowledge(document_id: str, request: Request) -> dict:
    require_admin(request)
    repository = _repository()
    try:
        embedder, model, revision, dimension, weights_loaded = _publish_embedding(repository)
        return repository.publish(
            document_id,
            embedder=embedder,
            embedding_model=model,
            embedding_revision=revision,
            expected_dim=dimension,
            weights_loaded=weights_loaded,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="document_not_found") from None
    except SourceStorageError as exc:
        raise _storage(exc) from exc


@router.post("/knowledge/{document_id}/unpublish")
def unpublish_knowledge(document_id: str, request: Request) -> dict:
    require_admin(request)
    try:
        return _repository().unpublish(document_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="document_not_found") from None
    except SourceStorageError as exc:
        raise _storage(exc) from exc


@router.get("/relations")
def list_relations(request: Request) -> dict:
    require_admin(request)
    relations = _repository().list_relations()
    return {"relations": relations, "count": len(relations)}


@router.post("/knowledge/{document_id}/relations")
def add_relation(document_id: str, payload: RelationIn, request: Request) -> dict:
    require_admin(request)
    try:
        return _repository().add_relation(document_id, payload.model_dump())
    except KeyError:
        raise HTTPException(status_code=404, detail="document_not_found") from None
    except SourceStorageError as exc:
        raise _storage(exc) from exc


@router.delete("/knowledge/{document_id}/relations/{relation_key:path}")
def remove_relation(document_id: str, relation_key: str, request: Request) -> dict:
    require_admin(request)
    try:
        _repository().delete_relation(document_id, relation_key)
    except KeyError:
        raise HTTPException(status_code=404, detail="relation_not_found") from None
    return {"ok": True}


@router.get("/portfolio")
def list_portfolio(request: Request) -> dict:
    require_admin(request)
    return {"projects": [item.model_dump() for item in _repository().list_projects()], "image_upload": False}


@router.put("/portfolio/{slug}")
def save_portfolio(slug: str, payload: ProjectIn, request: Request) -> dict:
    require_admin(request)
    if payload.slug != slug:
        raise HTTPException(status_code=422, detail="project_slug_mismatch")
    try:
        record = _repository().save_project(payload.model_dump())
    except SourceStorageError as exc:
        raise _storage(exc) from exc
    return record.model_dump()


@router.get("/source-transfer/plan")
def source_transfer_plan(request: Request) -> dict:
    """Plan the documents already in the admin store. Does not read the vault or write Neo4j."""
    require_admin(request)
    repository = _repository()
    documents, relations = repository.transfer_inputs()
    plan = build_source_transfer_plan(documents, relations, {})
    return plan.summary()


@router.get("/chat-queries")
def list_chat_queries_route(
    request: Request,
    status: str | None = Query(default=None, max_length=40),
    skip: int = Query(default=0, ge=0, le=100_000),
) -> dict:
    from app.chat_log import list_chat_queries

    require_admin(request)
    manager = getattr(request.app.state, "neo4j", None)
    if manager is None or not manager.is_connected:
        raise HTTPException(status_code=503, detail="neo4j_unavailable")
    try:
        return list_chat_queries(
            manager, status=status, skip=skip, retention_days=get_settings().chat_query_retention_days
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail="neo4j_unavailable") from exc
