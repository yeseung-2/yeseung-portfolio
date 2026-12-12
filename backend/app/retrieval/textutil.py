from __future__ import annotations

from pathlib import Path


def public_source_labels(source: object) -> list[str]:
    """Drop local absolute paths and empty labels before user-facing output."""
    if source is None:
        return []
    items = source if isinstance(source, (list, tuple)) else [source]
    labels: list[str] = []
    for item in items:
        text = str(item).strip()
        if not text:
            continue
        if text.startswith("/") or text.startswith("\\") or ":\\" in text or "/Users/" in text:
            continue
        if "\\" in text and Path(text).is_absolute():
            continue
        labels.append(text)
    return labels


def estimate_tokens(text: str) -> int:
    """Rough budget counter (not the BGE tokenizer). About 2 chars per token for Korean."""
    stripped = text.strip()
    if not stripped:
        return 0
    return max(1, len(stripped) // 2)
