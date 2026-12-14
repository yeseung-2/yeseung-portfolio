from __future__ import annotations

import logging
import os
import threading
from functools import lru_cache
from pathlib import Path
from typing import Sequence

import numpy as np

logger = logging.getLogger(__name__)

MODEL_ID = "BAAI/bge-m3"
EMBEDDING_DIM = 1024
_model_lock = threading.Lock()


def _project_cache_root() -> Path:
    backend_root = Path(__file__).resolve().parent.parent
    project_root = backend_root.parent
    return project_root / ".cache"


def ensure_hf_cache_env() -> dict[str, str]:
    cache = _project_cache_root()
    hf = cache / "huggingface"
    st = cache / "sentence-transformers"
    env = {
        "HF_HOME": str(hf),
        "HF_HUB_CACHE": str(hf / "hub"),
        "SENTENCE_TRANSFORMERS_HOME": str(st),
        "TORCH_HOME": str(cache / "torch"),
        "PIP_CACHE_DIR": str(cache / "pip"),
    }
    for key, value in env.items():
        os.environ.setdefault(key, value)
    return env


def _select_device() -> str:
    try:
        import torch

        if torch.backends.mps.is_available():
            try:
                _ = torch.zeros(1, device="mps")
                return "mps"
            except Exception:
                logger.warning("MPS available but failed; falling back to CPU")
        return "cpu"
    except ImportError:
        return "cpu"


def local_bge_snapshot() -> Path | None:
    """Return the snapshot directory named by the local ref, if weights are cached."""
    root = _project_cache_root() / "sentence-transformers" / "models--BAAI--bge-m3"
    ref = root / "refs" / "main"
    if not ref.is_file():
        return None
    commit = ref.read_text(encoding="utf-8").strip()
    snapshot = root / "snapshots" / commit
    if (snapshot / "model.safetensors").is_file() or (snapshot / "pytorch_model.bin").is_file():
        return snapshot
    return None


def get_embedding_model():
    """``lru_cache`` alone lets two first calls load the weights twice."""
    with _model_lock:
        return _load_embedding_model()


@lru_cache(maxsize=1)
def _load_embedding_model():
    ensure_hf_cache_env()
    from sentence_transformers import SentenceTransformer

    device = _select_device()
    snapshot = local_bge_snapshot()
    model_path = str(snapshot) if snapshot is not None else MODEL_ID
    model_kwargs: dict[str, object] = {"local_files_only": True}
    if snapshot is not None and (snapshot / "model.safetensors").is_file():
        model_kwargs["use_safetensors"] = True
    model = SentenceTransformer(
        model_path,
        device=device,
        model_kwargs=model_kwargs,
    )
    return model


@lru_cache(maxsize=1)
def get_tokenizer_for_chunk_stats():
    """Token counting for chunk stats without loading full transformer weights when possible."""
    ensure_hf_cache_env()
    try:
        from transformers import AutoTokenizer

        return AutoTokenizer.from_pretrained(MODEL_ID, local_files_only=True)
    except OSError:
        logger.info(
            "Chunk stats: tokenizer-only local load failed; using SentenceTransformer tokenizer"
        )
        return get_tokenizer()


def get_model_revision() -> str | None:
    model = get_embedding_model()
    return getattr(getattr(model, "model", model), "name_or_path", MODEL_ID)


def get_tokenizer():
    model = get_embedding_model()
    return model.tokenizer


def encode_texts(
    texts: Sequence[str],
    *,
    batch_size: int = 8,
    normalize: bool = True,
) -> np.ndarray:
    model = get_embedding_model()
    vectors = model.encode(
        list(texts),
        batch_size=batch_size,
        convert_to_numpy=True,
        normalize_embeddings=normalize,
        show_progress_bar=False,
    )
    validate_embeddings(vectors)
    return vectors


def validate_embeddings(vectors: np.ndarray) -> None:
    if vectors.ndim != 2:
        raise ValueError(f"expected 2D embeddings, got shape {vectors.shape}")
    if vectors.shape[1] != EMBEDDING_DIM:
        raise ValueError(f"expected dim {EMBEDDING_DIM}, got {vectors.shape[1]}")
    if not np.isfinite(vectors).all():
        raise ValueError("embeddings contain non-finite values")
    if not np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-3):
        raise ValueError("embeddings are not L2-normalized")