"""Loopback-only review API.

A forwarded header is rejected. Hiding the URL is not the access control.
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.knowledge.errors import MigrationApplyDisabled
from app.knowledge.review_service import (
    build_approved_manifest,
    detail,
    list_rows,
    load_catalog,
    load_progress,
    save_decision,
    save_progress,
)

router = APIRouter(prefix="/local-admin/review", tags=["local-admin"])

_LOOPBACK = {"127.0.0.1", "::1"}
_PROJECT = Path(__file__).resolve().parents[2].parent


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    disposition: str
    accepted_decisions: list[str] = Field(default_factory=list)


def local_admin_enabled() -> bool:
    """Public operational mode leaves this API off unless it is explicitly enabled."""
    if os.environ.get("KNOWLEDGE_RUNTIME") == "operational" and "LOCAL_ADMIN_ENABLED" not in os.environ:
        return False
    return os.environ.get("LOCAL_ADMIN_ENABLED", "1").lower() not in {"0", "false", "off", "no"}


def require_loopback(request: Request) -> None:
    if not local_admin_enabled():
        raise HTTPException(status_code=404, detail="local_admin_disabled")
    if request.headers.get("x-forwarded-for") or request.headers.get("forwarded"):
        raise HTTPException(status_code=403, detail="local_admin_forbidden")
    host = request.client.host if request.client else ""
    if host not in _LOOPBACK:
        raise HTTPException(status_code=403, detail="local_admin_forbidden")


def review_paths() -> tuple[Path, Path, Path, Path]:
    # No default: a missing vault answers 503 through ``_catalog``.
    vault = Path(os.environ.get("KNOWLEDGE_VAULT_PATH") or _PROJECT / "vault-not-configured")
    policy = Path(
        os.environ.get(
            "KNOWLEDGE_POLICY_PATH",
            str(_PROJECT / "data" / "publication_policy.json"),
        )
    )
    progress = Path(
        os.environ.get(
            "KNOWLEDGE_REVIEW_PROGRESS",
            str(_PROJECT / ".cache" / "knowledge-migration" / "review-progress.json"),
        )
    )
    manifest = Path(
        os.environ.get(
            "KNOWLEDGE_APPROVED_MANIFEST",
            str(_PROJECT / ".cache" / "knowledge-migration" / "approved-manifest.json"),
        )
    )
    return vault, policy, progress, manifest


def _catalog():
    vault, policy, _progress, _manifest = review_paths()
    try:
        return load_catalog(vault, policy)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=type(exc).__name__) from exc


def _http(exc: MigrationApplyDisabled) -> HTTPException:
    status = 409 if "blocked" in str(exc) or "unreviewed" in str(exc) else 422
    return HTTPException(status_code=status, detail=str(exc))


@router.get("/documents")
def documents(
    review_filter: str = "all",
    document_type: str | None = None,
    _local: None = Depends(require_loopback),
) -> dict:
    _vault, _policy, progress_path, _manifest = review_paths()
    catalog = _catalog()
    progress = load_progress(progress_path)
    rows = list_rows(catalog, progress, review_filter=review_filter, document_type=document_type)
    return {"documents": rows, "count": len(rows)}


@router.get("/documents/{document_id}")
def document_detail(document_id: str, _local: None = Depends(require_loopback)) -> dict:
    _vault, _policy, progress_path, _manifest = review_paths()
    catalog = _catalog()
    progress = load_progress(progress_path)
    try:
        return detail(catalog, progress, document_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="document_not_found") from None


@router.put("/documents/{document_id}")
def put_decision(
    document_id: str,
    payload: DecisionIn,
    _local: None = Depends(require_loopback),
) -> dict:
    _vault, _policy, progress_path, _manifest = review_paths()
    catalog = _catalog()
    progress = load_progress(progress_path)
    try:
        entry = save_decision(
            catalog,
            progress,
            document_id,
            disposition=payload.disposition,
            accepted_decisions=payload.accepted_decisions,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="document_not_found") from None
    except MigrationApplyDisabled as exc:
        raise _http(exc) from exc
    save_progress(progress_path, progress)
    return entry.model_dump()


@router.post("/manifest")
def post_manifest(_local: None = Depends(require_loopback)) -> dict:
    _vault, _policy, progress_path, manifest_path = review_paths()
    catalog = _catalog()
    progress = load_progress(progress_path)
    try:
        return build_approved_manifest(
            catalog,
            progress,
            manifest_path,
            projection_notes=[],
            stored_revisions=["BAAI/bge-m3"],
        )
    except MigrationApplyDisabled as exc:
        raise _http(exc) from exc
