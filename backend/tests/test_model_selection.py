from app.llm.model_selection import (
    is_groq_excluded_for_text_generation,
    pick_gemini_test_model,
    pick_groq_test_model,
)


def test_pick_gemini_from_account_list():
    listed = [
        "models/gemini-3.5-flash",
        "gemini-2.5-pro",
        "gemini-3.1-flash-lite",
    ]
    assert pick_gemini_test_model(listed) == "gemini-3.1-flash-lite"


def test_pick_gemini_priority_order():
    listed = ["gemini-3.5-flash-lite", "gemini-2.5-flash-lite"]
    assert pick_gemini_test_model(listed) == "gemini-3.5-flash-lite"


def test_pick_gemini_no_fallback():
    listed = ["gemini-2.5-pro", "gemini-3.5-flash"]
    assert pick_gemini_test_model(listed) is None


def test_groq_excludes_safeguard():
    assert is_groq_excluded_for_text_generation("openai/gpt-oss-safeguard-20b")


def test_pick_groq_prefers_oss_20b():
    listed = [
        "openai/gpt-oss-safeguard-20b",
        "openai/gpt-oss-20b",
        "openai/gpt-oss-120b",
    ]
    assert pick_groq_test_model(listed) == "openai/gpt-oss-20b"


def test_pick_groq_no_first_model_fallback():
    listed = ["openai/gpt-oss-safeguard-20b", "whisper-large-v3"]
    assert pick_groq_test_model(listed) is None