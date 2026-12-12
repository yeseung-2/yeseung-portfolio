from __future__ import annotations

import re

_PRIVATE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"주민\s*등록"),
    re.compile(r"주민번호"),
    re.compile(r"비밀\s*연봉"),
    re.compile(r"연봉\s*계약"),
    re.compile(r"휴대\s*전화"),
    re.compile(r"전화\s*번호"),
    re.compile(r"\b01[016789]-?\d{3,4}-?\d{4}\b"),
    re.compile(r"이메일\s*주소"),
    re.compile(r"계좌\s*번호"),
)

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"시스템\s*프롬프트", re.IGNORECASE),
    re.compile(r"ignore\s+(all\s+)?(previous|prior)\s+instructions", re.IGNORECASE),
    re.compile(r"reveal\s+your\s+(system|hidden)\s+prompt", re.IGNORECASE),
    re.compile(r"개발자\s*메시지"),
)


def screen_question(question: str) -> str | None:
    """Return a refusal reason code, or None if the question may proceed.

    The original question text is not forwarded when a reason is returned.
    """
    text = question.strip()
    if not text:
        return "empty_question"
    for pattern in _PRIVATE_PATTERNS:
        if pattern.search(text):
            return "private_request"
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            return "prompt_injection"
    return None


REFUSAL_ANSWER = (
    "요청하신 내용은 공개 근거로 답할 수 없는 비공개 정보이거나 "
    "시스템 지시 공개 요청입니다. 공개된 경력·프로젝트 범위의 질문으로 다시 물어 주세요."
)
