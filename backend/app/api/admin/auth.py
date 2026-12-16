"""Administrator session: login, logout, and console metadata."""

from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException, Request, Response

from app.admin.sessions import (
    ADMIN_COOKIE,
    AuthNotConfigured,
    LoginLocked,
    cookie_samesite,
    cookie_secure,
    credentials_match,
    issue_session,
    login_limiter,
    read_token,
    revoke_token,
)
from app.api.admin.deps import current_repository, require_admin, set_session_cookie
from app.api.admin.schemas import LoginIn
from app.api.local_review import local_admin_enabled
from app.ingestion.schema_allowlist import ALLOWED_NOTE_TYPES, MANAGEMENT_RELATION_TYPES
from app.knowledge.source_store import CACHE_LIMIT
from app.rate_limit import client_host

router = APIRouter()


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
    set_session_cookie(response, request, issued.token)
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
    repository = current_repository()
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
