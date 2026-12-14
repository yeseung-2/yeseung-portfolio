"""Public site from published management records.

Operational mode does not read the vault or review-progress.json. It also
does not substitute synthetic content. Drafts are not part of the input.
"""

from __future__ import annotations

import os

from app.ingestion.publication_policy import PublicationPolicyError
from app.knowledge.public_content import PublicContentError, PublicDisplay, PublicSite, build_public_site
from app.knowledge.publication import load_strict_publication_policy
from app.knowledge.source_store import get_source_repository


def load_published_site() -> PublicSite:
    repository = get_source_repository()
    if getattr(repository, "available", True) is False:
        raise PublicContentError("neo4j_unavailable")
    if not hasattr(repository, "published_documents"):
        raise PublicContentError("content_source_not_configured")
    policy = repository.policy
    if policy is None:
        policy_path = os.environ.get("KNOWLEDGE_POLICY_PATH")
        if not policy_path:
            raise PublicContentError("publication_policy_missing")
        try:
            policy = load_strict_publication_policy(policy_path)
        except PublicationPolicyError as exc:
            raise PublicContentError("publication_policy_missing") from exc
    payload = repository.public_display_payload()
    display = None if payload is None else PublicDisplay.model_validate(payload)
    return build_public_site(
        repository.published_documents(),
        repository.published_relation_list(),
        policy,
        repository.published_progress(),
        display,
    )
