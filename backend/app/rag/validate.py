from __future__ import annotations

import re

from app.llm.response_constants import ALLOWED_RESPONSE_STATUSES
from app.llm.response_parser import parse_model_response
from app.retrieval.models import EvidenceItem

SAFE_UNVERIFIED_ANSWER = (
    "모델 응답의 형식을 확인하지 못했거나 출처가 전달된 근거와 일치하지 않아 "
    "이 답변은 제공하지 않습니다."
)

_MD_CITE_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_PAREN_BRACKET_CITE = re.compile(r"\(\s*\[([^\[\]]+)\]\s*\)")
_BRACKET_CITE = re.compile(r"\s*\[([^\[\]]+)\](?!\()")
_PAREN_CITE = re.compile(r"\s*\(([^()]+)\)")
_EMPTY_PARENS = re.compile(r"\s*\(\s*\)")


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out


def strip_inline_citation_markers(answer: str, citation_ids: list[str]) -> str:
    """Remove note-id citation markers from answer body; IDs belong in citations only."""
    if not citation_ids or not answer:
        return answer
    allowed = frozenset(citation_ids)

    def is_citation_ref(inner: str) -> bool:
        parts = [part.strip() for part in inner.split(",") if part.strip()]
        return bool(parts) and all(part in allowed for part in parts)

    text = answer
    text = _MD_CITE_LINK.sub(
        lambda m: m.group(1) if m.group(2).strip() in allowed else m.group(0),
        text,
    )
    text = _PAREN_BRACKET_CITE.sub(lambda m: "" if is_citation_ref(m.group(1)) else m.group(0), text)
    text = _BRACKET_CITE.sub(lambda m: "" if is_citation_ref(m.group(1)) else m.group(0), text)
    text = _PAREN_CITE.sub(
        lambda m: "" if is_citation_ref(m.group(1).strip()) else m.group(0),
        text,
    )
    return _EMPTY_PARENS.sub("", text)


def validate_model_output(raw_text: str, evidence: list[EvidenceItem]) -> dict:
    """Check JSON shape and citation IDs. Does not rewrite invalid citation lists."""
    allowed_ids = {item.note_id for item in evidence}
    parsed = parse_model_response(raw_text)
    if not parsed.parse_ok or not parsed.schema_valid or parsed.status not in ALLOWED_RESPONSE_STATUSES:
        return _safe("malformed_json")

    citations = _dedupe_preserve_order(list(parsed.citations))
    invalid = [cite for cite in citations if cite not in allowed_ids]
    if invalid:
        return _safe("invalid_citation")

    if parsed.status in {"answered", "partial"} and not citations:
        return _safe("answered_without_citation")

    if parsed.status in {"answered", "partial"} and not evidence:
        return _safe("answered_without_evidence")

    answer = strip_inline_citation_markers(parsed.answer or "", citations)

    return {
        "status": parsed.status,
        "answer": answer,
        "citations": citations,
        "validation": "ok",
        "semantic_fact_check": "not_performed",
    }


def _safe(reason: str) -> dict:
    return {
        "status": "insufficient_evidence",
        "answer": SAFE_UNVERIFIED_ANSWER,
        "citations": [],
        "validation": reason,
        "semantic_fact_check": "not_performed",
    }