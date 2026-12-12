from __future__ import annotations

# Chat API status values. The set is part of the public response contract.
ALLOWED_RESPONSE_STATUSES: frozenset[str] = frozenset(
    {
        "answered",
        "partial",
        "insufficient_evidence",
        "clarification_required",
        "restricted",
        "unrelated",
    }
)
