from __future__ import annotations

import re

VECTOR_INDEX_NAME = "portfolio_chunk_embedding"
VECTOR_DIM = 1024

_REL_TYPE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]*$")


def assert_safe_relation_type(rel_type: str, allowed: frozenset[str]) -> str:
    if rel_type not in allowed:
        raise ValueError(f"relation type not allowed: {rel_type}")
    if not _REL_TYPE_PATTERN.match(rel_type):
        raise ValueError(f"unsafe relation type format: {rel_type}")
    return rel_type


def constraint_statements() -> list[str]:
    return [
        "CREATE CONSTRAINT note_id_unique IF NOT EXISTS "
        "FOR (n:Note) REQUIRE n.id IS UNIQUE",
        "CREATE CONSTRAINT chunk_id_unique IF NOT EXISTS "
        "FOR (c:Chunk) REQUIRE c.id IS UNIQUE",
    ]


def vector_index_create_statement() -> str:
    return (
        f"CREATE VECTOR INDEX {VECTOR_INDEX_NAME} IF NOT EXISTS "
        "FOR (c:Chunk) ON (c.embedding) "
        "OPTIONS { indexConfig: { "
        f"`vector.dimensions`: {VECTOR_DIM}, "
        "`vector.similarity_function`: 'cosine' "
        "} }"
    )


def check_vector_index_conflicts(records: list[dict]) -> list[str]:
    issues: list[str] = []
    for row in records:
        name = row.get("name") or row.get("indexName")
        if not name:
            continue
        if name == VECTOR_INDEX_NAME:
            continue
        if row.get("type") == "VECTOR" and row.get("labelsOrTypes") == ["Chunk"]:
            issues.append(f"conflicting_chunk_vector_index:{name}")
    return issues