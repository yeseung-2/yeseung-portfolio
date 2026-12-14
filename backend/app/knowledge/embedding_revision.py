"""Local embedding revision metadata.

This module reads cache pointers only. It does not download weights and does
not load the embedding model.
"""

from __future__ import annotations

import re
from pathlib import Path

from app.embedding import EMBEDDING_DIM, MODEL_ID, _project_cache_root
from app.knowledge.legacy import VectorReuseAssessment

_COMMIT = re.compile(r"^[0-9a-f]{40}$")


def _cache_root(cache_root: Path | None) -> Path:
    return cache_root if cache_root is not None else _project_cache_root()


def read_local_embedding_revision(cache_root: Path | None = None) -> dict[str, str | None]:
    """Return the local BGE-M3 ref, if the cache pointer is present."""
    root = _cache_root(cache_root)
    ref = root / "sentence-transformers" / "models--BAAI--bge-m3" / "refs" / "main"
    commit = None
    if ref.is_file():
        text = ref.read_text(encoding="utf-8").strip()
        if _COMMIT.match(text):
            commit = text
    return {"embedding_model": MODEL_ID, "local_commit": commit}


def identity_confirmed(stored_revisions: list[str], local_commit: str | None) -> bool:
    """True only when every stored revision is the local weight commit."""
    if not local_commit or not stored_revisions:
        return False
    return all(item == local_commit for item in stored_revisions)


def execution_reuse(
    assessments: list[VectorReuseAssessment],
    *,
    identity_confirmed: bool,
) -> list[VectorReuseAssessment]:
    """Force a first-migration re-embed when the weight revision is unproven."""
    if identity_confirmed:
        return list(assessments)
    revised: list[VectorReuseAssessment] = []
    for item in assessments:
        if item.disposition in {"possible_reuse", "definitive_reuse"}:
            revised.append(
                VectorReuseAssessment(
                    document_id=item.document_id,
                    disposition="reembed",
                    reasons=item.reasons + ["revision_identity_unconfirmed"],
                )
            )
            continue
        revised.append(item)
    return revised


def initial_embedding_plan(
    *,
    stored_revisions: list[str],
    cache_root: Path | None = None,
) -> dict[str, object]:
    local = read_local_embedding_revision(cache_root)
    confirmed = identity_confirmed(stored_revisions, local["local_commit"])
    return {
        "embedding_model": MODEL_ID,
        "embedding_revision": local["local_commit"],
        "embedding_dimension": EMBEDDING_DIM,
        "chunking_strategy": "structure",
        "embedding_input_hash_prefix": "knowledge-embedding-input-v1",
        "normalization": "nfc-lf-rstrip",
        "identity_confirmed": confirmed,
        "action": "reuse_existing_vectors" if confirmed else "reembed_approved_with_local_revision",
    }
