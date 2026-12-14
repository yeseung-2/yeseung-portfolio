"""Deterministic hashes for knowledge documents.

Content hash and embedding-input hash are separate. Metadata changes must not
change either hash. Normalization is applied to a copy; stored Markdown is
left unchanged.

Rules:
- Unicode NFC
- CRLF and CR become LF
- trailing ASCII space and tab are removed per line
- leading and trailing blank edges of the whole string are removed
- metadata JSON uses sorted keys, compact separators, and UTF-8
- source list order is preserved
- document IDs are opaque; a suffix such as ``-V2`` is not a revision number
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from typing import Any

CONTENT_HASH_PREFIX = "knowledge-content-v1"
EMBEDDING_INPUT_HASH_PREFIX = "knowledge-embedding-input-v1"
METADATA_HASH_PREFIX = "knowledge-metadata-v1"

METADATA_FIELDS = (
    "id",
    "type",
    "source",
    "source_form",
    "visibility",
    "verified",
    "review_status",
    "approval",
    "verification_scope",
    "retrieval_policy",
    "sensitive_public",
    "related",
    "links",
    "publication_categories",
    "third_party",
    "extra_metadata",
)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_text(value: str | None) -> str:
    text = unicodedata.normalize("NFC", value or "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip(" \t") for line in text.split("\n")]
    return "\n".join(lines).strip()


def normalize_source(value: object) -> tuple[list[str], str]:
    """Return ``(items, form)`` where form is string, list, or missing."""
    if value is None:
        return [], "missing"
    if isinstance(value, str):
        item = value.strip()
        return ([item] if item else []), "string"
    if isinstance(value, list):
        items: list[str] = []
        for item in value:
            if not isinstance(item, str):
                raise TypeError("source_item_not_string")
            stripped = item.strip()
            if stripped:
                items.append(stripped)
        return items, "list"
    raise TypeError("source_must_be_string_or_list")


def embedding_input_text(title: str, body: str) -> str:
    """Text that structure-strategy chunking embeds: title, blank line, body."""
    return f"{normalize_text(title)}\n\n{normalize_text(body)}".strip()


def content_hash(title: str, body: str) -> str:
    payload = (
        CONTENT_HASH_PREFIX
        + "\n"
        + normalize_text(title)
        + "\n---\n"
        + normalize_text(body)
    )
    return sha256_text(payload)


def embedding_input_hash(title: str, body: str) -> str:
    payload = EMBEDDING_INPUT_HASH_PREFIX + "\n" + embedding_input_text(title, body)
    return sha256_text(payload)


def hash_precomposed_embedding_input(text: str) -> str:
    """Hash chunk text that is already the composed embedding input."""
    payload = EMBEDDING_INPUT_HASH_PREFIX + "\n" + normalize_text(text)
    return sha256_text(payload)


def metadata_hash(metadata: dict[str, Any]) -> str:
    canonical = json.dumps(
        metadata,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return sha256_text(METADATA_HASH_PREFIX + "\n" + canonical)


def metadata_payload(fields: dict[str, Any]) -> dict[str, Any]:
    return {key: fields.get(key) for key in METADATA_FIELDS}


def basis_hash(basis: str) -> str:
    return sha256_text("knowledge-basis-v1\n" + normalize_text(basis))
