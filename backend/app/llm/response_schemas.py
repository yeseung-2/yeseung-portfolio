from __future__ import annotations

from pydantic import BaseModel, Field


class ParsedModelResponse(BaseModel):
    raw_text: str
    parse_ok: bool
    parse_error: str | None = None
    status: str | None = None
    answer: str | None = None
    citations: list[str] = Field(default_factory=list)
    schema_valid: bool = False
