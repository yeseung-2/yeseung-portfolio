from __future__ import annotations

ALLOWED_NOTE_TYPES: frozenset[str] = frozenset(
    {
        "activities",
        "awards",
        "career",
        "certifications",
        "education",
        "problem_solving",
        "feedback",
        "projects",
        "project_contribution",
        "profile",
        "skills",
        "training",
        "values",
        "career_vision",
    }
)

ALLOWED_RELATION_TYPES: frozenset[str] = frozenset(
    {
        "DESCRIBES_EXPERIENCE_IN",
        "HAS_EXPERIENCE_EVIDENCE",
        "HAS_RELATED_EXPERIENCE",
        "RELATED_EXPERIENCE",
        "PARTICIPATED_IN_ACTIVITY",
        "MOTIVATED_PARTICIPATION_IN",
        "HAS_VALUES_RECORD",
        "PARTICIPATED_IN",
        "RECEIVED_AWARD",
        "ELABORATES",
        "MOTIVATED_BY",
        "HAS_DEVELOPMENT_STAGE",
        "HAS_FEEDBACK",
        "HAS_CAREER_GOAL_RECORD",
        "HAS_WORK_EXPERIENCE",
        "INCLUDES_PROJECT",
        "RELATED_TO",
        "DEVELOPED_INTO",
        "ATTENDED_TRAINING",
        "HAS_CREDENTIAL_RECORD",
        "HAS_EDUCATION",
        "HAS_PEER_FEEDBACK",
        "HAS_SKILL_ASSESSMENT",
        "INFORMS_CAREER_GOAL",
        "PREFERS_PROJECT",
    }
)

SYSTEM_RELATION_TYPES: frozenset[str] = frozenset({"HAS_CHUNK"})

# Explicit vault relations that stay on the management graph.
# They are not added to the RAG retrieval allowlist and are not rewritten
# into an allowed type.
MANAGEMENT_ONLY_RELATION_TYPES: frozenset[str] = frozenset(
    {
        "CONTACT_OF",
        "CONTRIBUTION_TO",
        "HAS_REVIEW_SCOPE",
        "SUMMARIZES",
    }
)

MANAGEMENT_RELATION_TYPES: frozenset[str] = (
    ALLOWED_RELATION_TYPES | MANAGEMENT_ONLY_RELATION_TYPES
)

INGESTION_RELATION_ALLOWLIST: frozenset[str] = (
    ALLOWED_RELATION_TYPES | SYSTEM_RELATION_TYPES
)

# Optional mapping for tooling / future note-level category metadata (not auto-derived from input).
NOTE_TYPE_TO_DEFAULT_PUBLICATION_CATEGORIES: dict[str, frozenset[str]] = {
    "education": frozenset({"대학교 및 전공"}),
    "career": frozenset({"실명 및 영문명"}),
    "projects": frozenset({"프로젝트 상세 내용"}),
    "project_contribution": frozenset(
        {"개인별 기여도 및 기술 스택", "프로젝트 상세 내용"}
    ),
    "skills": frozenset({"기술적 약점 및 보완점"}),
    "awards": frozenset({"수상 및 대외활동"}),
    "activities": frozenset({"수상 및 대외활동"}),
    "training": frozenset({"어학 성적"}),
    "certifications": frozenset({"어학 성적"}),
    "problem_solving": frozenset(
        {"실패 및 갈등 경험 (익명화)", "기술적 약점 및 보완점"}
    ),
    "values": frozenset({"조직에 대한 가치관", "인생의 성공 기준"}),
    "career_vision": frozenset({"장학재단 설립이라는 장기 목표"}),
    "feedback": frozenset({"동료 설문 응답 (익명화)"}),
    "profile": frozenset({"실명 및 영문명"}),
}

# Categories that must not be embedded into RAG even if present on the portfolio site.
RAG_FORBIDDEN_PUBLICATION_CATEGORIES: frozenset[str] = frozenset(
    {
        "휴대전화 번호",
        "생년월일 및 나이",
        "프로필 사진",
        "이메일",
    }
)


class PublicationPolicyError(ValueError):
    """Publication policy file missing or structurally invalid."""