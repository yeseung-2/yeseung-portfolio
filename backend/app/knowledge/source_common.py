"""Errors, records, and embedding helpers shared by the source repository modules."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Callable

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from app.knowledge.source_store import MemorySourceRepository

Embedder = Callable[[str], list[float]]

CACHE_LIMIT = "in_flight_chat_requests_and_retrieval_cache_are_not_invalidated"
_ID_PREFIX = {
    "activities": "ACT",
    "awards": "AWD",
    "career": "CAR",
    "career_vision": "VIS",
    "certifications": "CERT",
    "education": "EDU",
    "feedback": "FB",
    "problem_solving": "PS",
    "profile": "PRO",
    "project_contribution": "PCON",
    "projects": "PRJ",
    "skills": "SKL",
    "training": "TRN",
    "values": "VAL",
}
_CLIENT_ID = re.compile(r"^[A-Z][A-Z0-9]*-[A-Z0-9]+(?:-[A-Z0-9]+)*$")
_SLUG = re.compile(r"^[a-z0-9-]{1,80}$")


class SourceStorageError(Exception):
    def __init__(self, code: str, details: list[str] | None = None) -> None:
        self.code = code
        self.details = list(details or [])
        super().__init__(code)


class PublishConflict(SourceStorageError):
    pass


class PortfolioRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    title: str
    summary: str = ""
    description: str | None = None
    role: str | None = None
    stage: str | None = None
    document_ids: list[str] = Field(default_factory=list)
    outcomes: list[dict[str, Any]] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    image_url: str | None = None
    links: list[dict[str, str]] = Field(default_factory=list)
    display_order: int = 0
    featured: bool = False
    public_enabled: bool = False
    consistency_errors: list[str] = Field(default_factory=list)


def stand_in_embedder(text: str) -> list[float]:
    """Deterministic vector used when weights are not loaded.

    This is not a BGE-M3 embedding. Callers record the model id separately
    so a later real revision is not treated as compatible.
    """

    del text
    return [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]


BATCH_EXCLUDED_IDS = frozenset({"PRJ-VERIFY-0704F"})


def run_publish_batch(
    store: Any,
    view: "MemorySourceRepository",
    document_ids: list[str],
    embed_many: Callable[[list[str]], list[list[float]]],
    options: dict[str, Any],
) -> list[dict[str, Any]]:
    """Publish approved documents one transaction each, with one embedding call.

    ``view`` is the state read before the batch. A document edited after that
    read asks for text that was not embedded and fails with a conflict.
    """

    results: dict[str, dict[str, Any]] = {}
    texts: dict[str, str] = {}
    for document_id in dict.fromkeys(document_ids):
        if document_id not in view.documents:
            results[document_id] = {"status": "failed", "errors": ["document_not_found"]}
            continue
        blocked = view._batch_blocked(document_id)
        checked = store.validate_publication(document_id) if blocked is None else {"ok": False, "errors": [blocked]}
        if not checked["ok"]:
            results[document_id] = {"status": "failed", "errors": checked["errors"]}
        elif view._publication_current(document_id):
            results[document_id] = {"status": "unchanged", "errors": []}
        else:
            results[document_id] = {"status": "pending", "errors": []}
            text = view.embed_text_for_publish(
                document_id,
                embedding_model=options["embedding_model"],
                embedding_revision=options["embedding_revision"],
            )
            if text is not None:
                texts[document_id] = text
    vectors: dict[str, list[float]] = {}
    if texts:
        unique = list(dict.fromkeys(texts.values()))
        vectors = dict(zip(unique, embed_many(unique), strict=True))

    def cached(text: str) -> list[float]:
        if text not in vectors:
            raise SourceStorageError("version_conflict")
        return vectors[text]

    for document_id, row in results.items():
        if row["status"] != "pending":
            continue
        try:
            published = store.publish(document_id, embedder=cached, **options)
            row.update(status="published", embedded=published["embedded"])
        except SourceStorageError as exc:
            row.update(status="failed", errors=[exc.code, *exc.details])
    return [{"id": document_id, **row} for document_id, row in results.items()]
