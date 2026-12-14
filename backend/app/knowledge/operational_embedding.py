"""Operational BGE-M3 embedder.

The function refuses the stand-in vector. It reads the local cache and does
not download weights. Publish calls it only after a document is approved for
publication. A failed load fails the publish.
"""

from __future__ import annotations

import os

from app.embedding import EMBEDDING_DIM, MODEL_ID
from app.knowledge.embedding_revision import read_local_embedding_revision
from app.knowledge.source_store import SourceStorageError

EXPECTED_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"


def require_bge_m3_batch_embedder() -> tuple[object, str]:
    """Return ``(embed_many, revision)`` or raise before any database write.

    The model is loaded on the first call and kept for the process.
    """
    local = read_local_embedding_revision()
    revision = local.get("local_commit")
    if revision != EXPECTED_REVISION:
        raise SourceStorageError("embedding_revision_mismatch")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"

    def embed_many(texts: list[str]) -> list[list[float]]:
        try:
            from app.embedding import encode_texts

            vectors = encode_texts(texts, normalize=True)
        except Exception as exc:
            raise SourceStorageError("embedding_weights_unavailable") from exc
        rows = [[float(value) for value in vector] for vector in vectors]
        if len(rows) != len(texts) or any(len(row) != EMBEDDING_DIM for row in rows):
            raise SourceStorageError("embedding_dimension_mismatch")
        return rows

    return embed_many, EXPECTED_REVISION


def require_bge_m3_embedder() -> tuple[object, str]:
    """Single-text form of the batch embedder."""
    embed_many, revision = require_bge_m3_batch_embedder()
    return (lambda text: embed_many([text])[0]), revision


def model_identity() -> dict[str, object]:
    local = read_local_embedding_revision()
    return {
        "embedding_model": MODEL_ID,
        "embedding_revision": local.get("local_commit"),
        "expected_revision": EXPECTED_REVISION,
        "revision_matches": local.get("local_commit") == EXPECTED_REVISION,
        "embedding_dimension": EMBEDDING_DIM,
        "chunking_strategy": "structure",
        "normalization": "nfc-lf-rstrip",
        "embedding_input_hash_prefix": "knowledge-embedding-input-v1",
        "weights_loaded": False,
    }
