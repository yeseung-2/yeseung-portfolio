import numpy as np
import pytest

from app.embedding import EMBEDDING_DIM, validate_embeddings


def test_validate_embeddings_ok():
    v = np.random.randn(3, EMBEDDING_DIM).astype(np.float32)
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    validate_embeddings(v)


def test_validate_wrong_dim():
    with pytest.raises(ValueError):
        validate_embeddings(np.zeros((2, 128)))


def test_validate_not_normalized():
    with pytest.raises(ValueError):
        validate_embeddings(np.ones((2, EMBEDDING_DIM)))