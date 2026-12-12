from __future__ import annotations

from app.llm.response_constants import ALLOWED_RESPONSE_STATUSES
from app.llm.response_parser import parse_model_response
from app.retrieval.models import EvidenceItem

SAFE_UNVERIFIED_ANSWER = (
    "모델 응답의 형식을 확인하지 못했거나 출처가 전달된 근거와 일치하지 않아 "
    "이 답변은 제공하지 않습니다."
)


def validate_model_output(raw_text: str, evidence: list[EvidenceItem]) -> dict:
    """Check JSON shape and citation IDs. Does not rewrite invalid citation lists."""
    allowed_ids = {item.note_id for item in evidence}
    parsed = parse_model_response(raw_text)
    if not parsed.parse_ok or not parsed.schema_valid or parsed.status not in ALLOWED_RESPONSE_STATUSES:
        return _safe("malformed_json")

    citations = list(parsed.citations)
    invalid = [cite for cite in citations if cite not in allowed_ids]
    if invalid:
        return _safe("invalid_citation")

    if parsed.status in {"answered", "partial"} and not citations:
        return _safe("answered_without_citation")

    if parsed.status in {"answered", "partial"} and not evidence:
        return _safe("answered_without_evidence")

    return {
        "status": parsed.status,
        "answer": parsed.answer or "",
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
