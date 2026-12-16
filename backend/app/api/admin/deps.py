"""Shared helpers for the administrator routes: session check, repository, errors."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException, Request, Response

from app.admin.sessions import (
    ADMIN_COOKIE,
    cookie_samesite,
    cookie_secure,
    csrf_matches,
    read_token,
    session_ttl,
)
from app.knowledge.source_store import SourceStorageError, get_source_repository, stand_in_embedder


def current_repository():
    found = get_source_repository()
    if getattr(found, "available", True) is False:
        raise HTTPException(status_code=503, detail="neo4j_unavailable")
    return found


def storage_error(exc: SourceStorageError) -> HTTPException:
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


def publish_embedding(repository):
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


def set_session_cookie(response: Response, request: Request, token: str) -> None:
    response.set_cookie(
        key=ADMIN_COOKIE,
        value=token,
        httponly=True,
        secure=cookie_secure(request.url.scheme),
        samesite=cookie_samesite(),
        max_age=session_ttl(),
        path="/",
    )




@contextmanager
def not_found_as_404(detail: str = "document_not_found") -> Iterator[None]:
    """Map a missing record to 404 and a storage refusal to its HTTP status."""
    try:
        yield
    except KeyError:
        raise HTTPException(status_code=404, detail=detail) from None
    except SourceStorageError as exc:
        raise storage_error(exc) from exc
