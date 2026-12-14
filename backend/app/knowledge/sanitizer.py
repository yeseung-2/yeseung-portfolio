"""Retrieval text for new RAG writes.

The original Markdown body is not modified. The linked-notes section is
removed because that cut makes the normalized vault body equal the existing
RAG export for every overlapping note. Other transforms are not inferred.

Line removal covers patterns this module can see. It does not establish that
the remaining text is free of personal information.
"""

from __future__ import annotations

import re

from app.ingestion.pii import _API_KEY, _BEARER, _DOB, _EMAIL, _PHONE, _RRN
from app.knowledge.hashing import embedding_input_hash, embedding_input_text, normalize_text

LINKED_NOTES_HEADING = "## 연결 노트"

_PROFILE_PHOTO = re.compile(r"프로필\s*사진|(?i:profile\s*photo)")

_LINE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email", _EMAIL),
    ("phone", _PHONE),
    ("resident_registration_number", _RRN),
    ("credential", _API_KEY),
    ("bearer", _BEARER),
    ("date_of_birth", _DOB),
    ("profile_photo", _PROFILE_PHOTO),
)


def strip_linked_notes_section(body: str) -> str:
    """Drop the suffix that starts at the linked-notes heading.

    Comparison against the existing RAG export established this cut. The
    suffix is not treated as a wikilink rewrite: those lines also contain
    other characters, and this function does not parse them.
    """
    normalized = normalize_text(body)
    marker = "\n" + LINKED_NOTES_HEADING
    index = normalized.find(marker)
    if index >= 0:
        return normalize_text(normalized[:index])
    if normalized.startswith(LINKED_NOTES_HEADING):
        return ""
    return normalized


def restricted_line_codes(text: str) -> list[str]:
    """Codes for lines that the retrieval sanitizer would remove."""
    found: list[str] = []
    for line in normalize_text(text).split("\n"):
        for code, pattern in _LINE_PATTERNS:
            if pattern.search(line) and code not in found:
                found.append(code)
    return found


def sanitize_retrieval_body(body: str) -> tuple[str, list[str]]:
    """Return ``(retrieval_body, removal_codes)`` without changing ``body``."""
    base = strip_linked_notes_section(body)
    removed: list[str] = []
    kept: list[str] = []
    for line in base.split("\n"):
        codes = [code for code, pattern in _LINE_PATTERNS if pattern.search(line)]
        if codes:
            for code in codes:
                if code not in removed:
                    removed.append(code)
            continue
        kept.append(line)
    return normalize_text("\n".join(kept)), removed


def retrieval_text(title: str, body: str) -> str:
    """Chunk text for a published document. Same composition as the legacy export."""
    return embedding_input_text(title, sanitize_retrieval_body(body)[0])


def retrieval_text_hash(title: str, body: str) -> str:
    return embedding_input_hash(title, sanitize_retrieval_body(body)[0])
