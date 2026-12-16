"""Document relations."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.admin.deps import current_repository, not_found_as_404, require_admin
from app.api.admin.schemas import RelationIn

router = APIRouter()


@router.get("/relations")
def list_relations(request: Request) -> dict:
    require_admin(request)
    relations = current_repository().list_relations()
    return {"relations": relations, "count": len(relations)}


@router.post("/knowledge/{document_id}/relations")
def add_relation(document_id: str, payload: RelationIn, request: Request) -> dict:
    require_admin(request)
    with not_found_as_404():
        return current_repository().add_relation(document_id, payload.model_dump())


@router.delete("/knowledge/{document_id}/relations/{relation_key:path}")
def remove_relation(document_id: str, relation_key: str, request: Request) -> dict:
    require_admin(request)
    with not_found_as_404("relation_not_found"):
        current_repository().delete_relation(document_id, relation_key)
    return {"ok": True}
