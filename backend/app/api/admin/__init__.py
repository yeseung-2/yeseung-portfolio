"""Authenticated administrator API.

Page URLs are not the access control. Mutations require the session cookie
and a CSRF header. Memory is used only when the source backend is memory.
Operational Neo4j mode fails when the database is unavailable.
"""

from fastapi import APIRouter

from app.api.admin import auth, chat_queries, knowledge, portfolio, relations
from app.api.admin.deps import require_admin

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])
# Knowledge goes before portfolio's profile routes only for readability; the
# literal /knowledge/review and /knowledge/publish-batch paths are registered
# ahead of /knowledge/{document_id} inside knowledge.router.
for module in (auth, knowledge, relations, portfolio, chat_queries):
    router.include_router(module.router)

__all__ = ["require_admin", "router"]
