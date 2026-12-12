from __future__ import annotations

import json
import re

from app.llm.response_constants import ALLOWED_RESPONSE_STATUSES
from app.llm.response_schemas import ParsedModelResponse

_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)


def extract_json_text(text: str) -> str:
    stripped = text.strip()
    match = _FENCE_RE.search(stripped)
    if match:
        return match.group(1).strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        return stripped
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end != -1 and end > start:
        return stripped[start : end + 1]
    return stripped


def parse_model_response(text: str) -> ParsedModelResponse:
    payload_text = extract_json_text(text)
    try:
        data = json.loads(payload_text)
    except json.JSONDecodeError as exc:
        return ParsedModelResponse(
            raw_text=text,
            parse_ok=False,
            parse_error=str(exc),
            schema_valid=False,
        )

    if not isinstance(data, dict):
        return ParsedModelResponse(
            raw_text=text,
            parse_ok=False,
            parse_error="top-level JSON is not an object",
            schema_valid=False,
        )

    status = data.get("status")
    answer = data.get("answer")
    citations_raw = data.get("citations", [])

    schema_valid = (
        isinstance(status, str)
        and status in ALLOWED_RESPONSE_STATUSES
        and isinstance(answer, str)
        and isinstance(citations_raw, list)
        and all(isinstance(c, str) for c in citations_raw)
    )

    citations = [str(c) for c in citations_raw] if isinstance(citations_raw, list) else []

    return ParsedModelResponse(
        raw_text=text,
        parse_ok=True,
        parse_error=None,
        status=str(status) if status is not None else None,
        answer=str(answer) if answer is not None else None,
        citations=citations,
        schema_valid=schema_valid,
    )
