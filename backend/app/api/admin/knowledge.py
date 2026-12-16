"""Knowledge documents: drafts, review, publication, and retrieval links."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.api.admin.deps import (
    current_repository,
    not_found_as_404,
    publish_embedding,
    require_admin,
)
from app.api.admin.schemas import DocumentIn, LinkChecksIn, PublishBatchIn, ReviewIn
from app.knowledge.source_store import stand_in_embedder

router = APIRouter()


@router.get("/knowledge")
def list_knowledge(request: Request, q: str = "", type: str | None = None) -> dict:
    require_admin(request)
    documents = current_repository().list_documents(query=q, document_type=type)
    return {"documents": documents, "count": len(documents)}


@router.post("/knowledge")
def create_knowledge(payload: DocumentIn, request: Request) -> dict:
    require_admin(request)
    with not_found_as_404():
        return current_repository().create_document(
            payload.model_dump(),
            sensitive_storage_approved=payload.sensitive_storage_approved,
        )


# These paths sit above ``/knowledge/{document_id}`` so they are not read as ids.
@router.get("/knowledge/review")
def review_list(request: Request) -> dict:
    require_admin(request)
    return {"documents": current_repository().review_rows()}


@router.put("/knowledge/{document_id}/review")
def save_review(document_id: str, payload: ReviewIn, request: Request) -> dict:
    """Record one review decision. Does not publish."""
    require_admin(request)
    repository = current_repository()
    approved = set((repository.policy or {}).get("approved_categories") or [])
    if not set(payload.publication_categories) <= approved:
        raise HTTPException(status_code=422, detail="category_not_approved")
    with not_found_as_404():
        return repository.save_review(document_id, payload.model_dump())


@router.post("/knowledge/publish-batch")
def publish_batch(payload: PublishBatchIn, request: Request) -> dict:
    """Publish a small group of approved documents. The studio sends groups in turn."""
    require_admin(request)
    repository = current_repository()
    with not_found_as_404():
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


@router.get("/knowledge/{document_id}")
def get_knowledge(document_id: str, request: Request) -> dict:
    require_admin(request)
    with not_found_as_404():
        return current_repository().get_document(document_id)


@router.put("/knowledge/{document_id}")
def save_knowledge(document_id: str, payload: DocumentIn, request: Request) -> dict:
    require_admin(request)
    with not_found_as_404():
        return current_repository().save_draft(
            document_id,
            payload.model_dump(),
            sensitive_storage_approved=payload.sensitive_storage_approved,
        )


@router.get("/knowledge/{document_id}/history")
def knowledge_history(document_id: str, request: Request) -> dict:
    require_admin(request)
    with not_found_as_404():
        return {"history": current_repository().history_for(document_id)}


@router.get("/knowledge/{document_id}/revisions")
def knowledge_revisions(document_id: str, request: Request) -> dict:
    require_admin(request)
    with not_found_as_404():
        return {"revisions": current_repository().revisions_for(document_id)}


@router.post("/knowledge/{document_id}/validate")
def validate_knowledge(document_id: str, request: Request) -> dict:
    require_admin(request)
    with not_found_as_404():
        return current_repository().validate_publication(document_id)


@router.get("/knowledge/{document_id}/link-retrieval")
def assess_retrieval(document_id: str, request: Request) -> dict:
    """Compare one document with its existing note. Reads only."""
    require_admin(request)
    with not_found_as_404():
        return current_repository().assess_existing_retrieval(document_id)


@router.post("/knowledge/{document_id}/link-retrieval")
def link_retrieval(document_id: str, payload: LinkChecksIn, request: Request) -> dict:
    """Transfer one existing note. This does not publish the document."""
    require_admin(request)
    with not_found_as_404():
        return current_repository().link_existing_retrieval(document_id, confirm_checks=payload.confirm_checks)


@router.post("/knowledge/{document_id}/publish")
def publish_knowledge(document_id: str, request: Request) -> dict:
    require_admin(request)
    repository = current_repository()
    with not_found_as_404():
        embedder, model, revision, dimension, weights_loaded = publish_embedding(repository)
        return repository.publish(
            document_id,
            embedder=embedder,
            embedding_model=model,
            embedding_revision=revision,
            expected_dim=dimension,
            weights_loaded=weights_loaded,
        )


@router.post("/knowledge/{document_id}/unpublish")
def unpublish_knowledge(document_id: str, request: Request) -> dict:
    require_admin(request)
    with not_found_as_404():
        return current_repository().unpublish(document_id)
