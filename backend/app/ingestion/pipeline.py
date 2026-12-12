from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.embedding import EMBEDDING_DIM, MODEL_ID, encode_texts, get_model_revision
from app.ingestion.chunking import apply_chunk_strategy
from app.ingestion.neo4j_loader import (
    Neo4jIngestVerifier,
    merge_chunk,
    merge_note,
    merge_semantic_relation,
    setup_schema,
    verify_ingest,
)
from app.ingestion.policy import load_ingestion_policy
from app.ingestion.schemas import ChunkStrategyName
from app.ingestion.validate import (
    filter_eligible_notes,
    filter_eligible_relations,
    validate_document,
)


@dataclass
class DryRunSummary:
    ok: bool
    note_count: int
    eligible_notes: int
    eligible_relations: int
    expected_chunks: int
    strategy: ChunkStrategyName
    errors: list[str]
    warnings: list[str]
    pii_finding_count: int
    isolated_note_count: int = 0
    isolated_note_ids: list[str] | None = None


def load_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def dry_run(
    data_path: Path,
    *,
    strategy: ChunkStrategyName = "structure",
    policy_path: Path | None = None,
    publication_policy_path: Path | None = None,
) -> DryRunSummary:
    raw = load_json(data_path)
    doc, report = validate_document(
        raw,
        policy_path=str(policy_path) if policy_path else None,
        publication_policy_path=(
            str(publication_policy_path) if publication_policy_path else None
        ),
    )
    if doc is None:
        return DryRunSummary(
            ok=False,
            note_count=0,
            eligible_notes=0,
            eligible_relations=0,
            expected_chunks=0,
            strategy=strategy,
            errors=report.errors,
            warnings=report.warnings,
            pii_finding_count=len(report.pii_findings),
            isolated_note_count=len(report.isolated_note_ids),
            isolated_note_ids=report.isolated_note_ids,
        )

    notes = filter_eligible_notes(doc, report)
    chunk_result = apply_chunk_strategy(notes, strategy)
    return DryRunSummary(
        ok=report.ok,
        note_count=len(doc.notes),
        eligible_notes=len(notes),
        eligible_relations=len(filter_eligible_relations(doc, report)),
        expected_chunks=len(chunk_result.chunks),
        strategy=strategy,
        errors=report.errors,
        warnings=report.warnings,
        pii_finding_count=len(report.pii_findings),
        isolated_note_count=len(report.isolated_note_ids),
        isolated_note_ids=report.isolated_note_ids,
    )


def apply_ingest(
    data_path: Path,
    session,
    *,
    strategy: ChunkStrategyName = "structure",
    policy_path: Path | None = None,
    publication_policy_path: Path | None = None,
) -> dict[str, Any]:
    from app.embedding import get_embedding_model, get_tokenizer

    policy = load_ingestion_policy(policy_path)
    raw = load_json(data_path)
    doc, report = validate_document(
        raw,
        policy_path=str(policy_path) if policy_path else None,
        publication_policy_path=(
            str(publication_policy_path) if publication_policy_path else None
        ),
    )
    if doc is None or not report.ok:
        raise ValueError(f"validation_failed: {report.errors}")

    notes = filter_eligible_notes(doc, report)
    relations = filter_eligible_relations(doc, report)

    model = get_embedding_model()
    tokenizer = get_tokenizer()
    encode = lambda t: tokenizer.encode(t, add_special_tokens=True)
    decode = lambda ids: tokenizer.decode(ids, skip_special_tokens=True)

    chunk_result = apply_chunk_strategy(
        notes, strategy, encode=encode, decode=decode
    )
    texts = [c.text for c in chunk_result.chunks]
    vectors = encode_texts(texts)
    if vectors.shape[0] != len(chunk_result.chunks):
        raise ValueError("embedding_count_mismatch")

    schema_info = setup_schema(session)
    revision = get_model_revision()

    for note in notes:
        merge_note(session, note, doc.schema_version)

    for chunk, vector in zip(chunk_result.chunks, vectors, strict=True):
        merge_chunk(
            session,
            chunk,
            vector.tolist(),
            embedding_model=MODEL_ID,
            embedding_revision=revision,
        )

    for rel in relations:
        merge_semantic_relation(
            session, rel, allowed_types=policy["allowed_relation_types"]
        )

    verifier = Neo4jIngestVerifier(
        expected_notes=len(notes),
        expected_chunks=len(chunk_result.chunks),
        expected_semantic_rels=len(relations),
        note_ids=[n.id for n in notes],
        chunk_ids=[c.id for c in chunk_result.chunks],
    )
    verification = verify_ingest(session, verifier)
    if not verification["ok"]:
        raise ValueError(f"partial_ingest_detected: {verification}")

    return {
        "schema": schema_info,
        "ingested_notes": len(notes),
        "ingested_chunks": len(chunk_result.chunks),
        "ingested_relations": len(relations),
        "embedding_dim": EMBEDDING_DIM,
        "verification": verification,
        "strategy": strategy,
    }