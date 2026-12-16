"""Public-site records: projects, profile recovery, and the source transfer plan."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.api.admin.deps import current_repository, not_found_as_404, require_admin
from app.api.admin.schemas import ProfileIn, ProjectIn
from app.knowledge.models import DocumentRelation
from app.knowledge.profile_recovery import PROFILE_ID, load_candidate, restricted_codes
from app.knowledge.source_transfer import build_source_transfer_plan

router = APIRouter()


@router.get("/profile-recovery")
def profile_candidate(request: Request) -> dict:
    """Sanitized PRO-001 candidate. Reads a prepared file, not the vault."""
    require_admin(request)
    candidate = load_candidate()
    saved = any(item["id"] == PROFILE_ID for item in current_repository().list_documents(query=PROFILE_ID))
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
    with not_found_as_404():
        return current_repository().restore_profile(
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


@router.get("/portfolio")
def list_portfolio(request: Request) -> dict:
    require_admin(request)
    return {"projects": [item.model_dump() for item in current_repository().list_projects()], "image_upload": False}


@router.put("/portfolio/{slug}")
def save_portfolio(slug: str, payload: ProjectIn, request: Request) -> dict:
    require_admin(request)
    if payload.slug != slug:
        raise HTTPException(status_code=422, detail="project_slug_mismatch")
    with not_found_as_404():
        record = current_repository().save_project(payload.model_dump())
    return record.model_dump()


@router.get("/source-transfer/plan")
def source_transfer_plan(request: Request) -> dict:
    """Plan the documents already in the admin store. Does not read the vault or write Neo4j."""
    require_admin(request)
    repository = current_repository()
    documents, relations = repository.transfer_inputs()
    plan = build_source_transfer_plan(documents, relations, {})
    return plan.summary()
