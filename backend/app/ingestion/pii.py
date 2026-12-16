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
_RRN = re.compile(r"(?<!\d)\d{6}-\d{7}(?!\d)")
_DOB = re.compile(r"생년월일|출생일|출생\s*연도|(?i:date of birth|\bDOB\b)")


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


def scan_restricted_knowledge_text(text: str, *, context: str) -> list[str]:
    """Baseline PII scan plus birth-date and resident-registration patterns.

    The evaluated ingestion path keeps using ``scan_text_for_pii``. Publication
    decisions for new writes use this stricter scan and return errors.
    """
    findings = scan_text_for_pii(text, context=context)
    if _RRN.search(text):
        findings.append(f"{context}:resident_registration_number")
    if _DOB.search(text):
        findings.append(f"{context}:date_of_birth")
    return findings

def mask_pii(text: str) -> str:
    """Replace contact details and secrets with placeholders before storage."""
    text = _BEARER.sub("[token]", text)
    text = _API_KEY.sub(lambda m: f"{m.group(1)}=[secret]", text)
    text = _EMAIL.sub("[email]", text)
    text = _RRN.sub("[id]", text)
    return _PHONE.sub("[phone]", text)
