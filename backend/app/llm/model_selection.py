"""Test-model selection for infrastructure checks (no arbitrary fallbacks)."""

from __future__ import annotations

GEMINI_TEST_MODEL_PRIORITY: list[str] = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash-lite",
]

GROQ_TEST_MODEL_PRIORITY: list[str] = [
    "openai/gpt-oss-20b",
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
]

OPENAI_TEST_MODEL_PRIORITY: list[str] = [
    "gpt-4o-mini",
    "gpt-4.1-mini",
    "gpt-4o",
]

_GROQ_EXCLUDED_FRAGMENTS: tuple[str, ...] = (
    "safeguard",
    "whisper",
    "distil-whisper",
    "playai-tts",
    "tts",
    "canopylabs",
    "orpheus",
)


def normalize_model_key(model_id: str) -> str:
    return model_id.removeprefix("models/").strip().lower()


def pick_gemini_test_model(listed_ids: list[str]) -> str | None:
    index = {normalize_model_key(m): m for m in listed_ids}
    for candidate in GEMINI_TEST_MODEL_PRIORITY:
        key = normalize_model_key(candidate)
        if key in index:
            return index[key]
    return None


def is_groq_excluded_for_text_generation(model_id: str) -> bool:
    lowered = model_id.lower()
    return any(fragment in lowered for fragment in _GROQ_EXCLUDED_FRAGMENTS)


def pick_groq_test_model(listed_ids: list[str]) -> str | None:
    eligible = [m for m in listed_ids if not is_groq_excluded_for_text_generation(m)]
    index = {m.lower(): m for m in eligible}
    for candidate in GROQ_TEST_MODEL_PRIORITY:
        if candidate.lower() in index:
            return index[candidate.lower()]
    return None


def pick_openai_test_model(listed_ids: list[str]) -> str | None:
    index = {m.lower(): m for m in listed_ids}
    for candidate in OPENAI_TEST_MODEL_PRIORITY:
        if candidate.lower() in index:
            return index[candidate.lower()]
    return None