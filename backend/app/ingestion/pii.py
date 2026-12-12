from __future__ import annotations

import re

_EMAIL = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
_PHONE = re.compile(
    r"(?<!\d)(?:\+?82[-.\s]?)?(?:0\d{1,2}[-.\s]?)?\d{3,4}[-.\s]?\d{4}(?!\d)"
)
_API_KEY = re.compile(
    r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*\S{8,}"
)
_BEARER = re.compile(r"(?i)bearer\s+[a-zA-Z0-9._-]{20,}")


def scan_text_for_pii(text: str, *, context: str) -> list[str]:
    findings: list[str] = []
    if _EMAIL.search(text):
        findings.append(f"{context}:email_pattern")
    if _PHONE.search(text):
        findings.append(f"{context}:phone_pattern")
    if _API_KEY.search(text):
        findings.append(f"{context}:credential_pattern")
    if _BEARER.search(text):
        findings.append(f"{context}:bearer_pattern")
    return findings