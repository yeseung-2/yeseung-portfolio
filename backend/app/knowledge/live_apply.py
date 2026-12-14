"""Confirmed live apply.

The production database is not contacted unless every gate is present and the
approved manifest carries a database fingerprint from a prior read. Embedding
runs only after that read and before the write transaction. A second read
immediately before the write aborts when the database changed.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.embedding import EMBEDDING_DIM, MODEL_ID
from app.knowledge.apply_engine import OfflineStore, prepare_migration_actions
from app.knowledge.cypher_guard import run_read
from app.knowledge.embedding_revision import execution_reuse, read_local_embedding_revision
from app.knowledge.errors import MigrationApplyDisabled
from app.knowledge.importer import import_vault
from app.knowledge.legacy import ApprovedMigrationManifest, review_corpus, source_fingerprint
from app.knowledge.neo4j_repository import (
    FINGERPRINT_QUERY,
    Neo4jMigrationRepository,
    db_fingerprint,
    missing_live_gates,
)
from app.knowledge.publication import load_strict_publication_policy
from app.knowledge.sanitizer import sanitize_retrieval_body


def _read_fingerprint(manager) -> str:
    manager.connect()
    with manager.session() as session:
        return db_fingerprint(run_read(session, FINGERPRINT_QUERY))


def apply_confirmed(
    *,
    vault: Path,
    policy_path: Path,
    approved_manifest: Path,
    backup_path: Path,
    snapshot_path: Path,
    plan_confirmed: bool,
    pii_cleared: bool,
    permit_live: bool,
    manager,
) -> dict:
    missing = missing_live_gates(
        permit_live=permit_live,
        approved_manifest=approved_manifest,
        backup_path=backup_path,
        snapshot_path=snapshot_path,
        plan_confirmed=plan_confirmed,
        pii_cleared=pii_cleared,
    )
    if missing:
        raise MigrationApplyDisabled(missing[0])
    payload = json.loads(approved_manifest.read_text(encoding="utf-8"))
    if not payload.get("projection_loaded") or not payload.get("db_fingerprint"):
        raise MigrationApplyDisabled("projection_not_loaded")
    imported = import_vault(vault)
    if source_fingerprint(imported.documents, imported.relations) != payload["source_fingerprint"]:
        raise MigrationApplyDisabled("source_drift")
    local = read_local_embedding_revision()
    if not local["local_commit"]:
        raise MigrationApplyDisabled("embedding_revision_required")
    current = _read_fingerprint(manager)
    if current != payload["db_fingerprint"]:
        raise MigrationApplyDisabled("projection_drift")
    policy = load_strict_publication_policy(policy_path)
    records, _relations = review_corpus(imported.documents, imported.relations, policy)
    manifest = ApprovedMigrationManifest.model_validate(
        {
            "source_fingerprint": payload["source_fingerprint"],
            "projection_fingerprint": payload["projection_fingerprint"],
            "selections": payload.get("selections") or [],
        }
    )
    retrieval = {
        document.id: sanitize_retrieval_body(document.body)[0] for document in imported.documents
    }

    def embedder(document_id: str) -> list[float]:
        from app.embedding import encode_texts

        vectors = encode_texts([retrieval[document_id]])
        return [float(value) for value in vectors[0]]

    actions = prepare_migration_actions(
        OfflineStore(),
        imported.documents,
        imported.relations,
        records,
        manifest,
        source_fingerprint=payload["source_fingerprint"],
        projection_fingerprint=payload["projection_fingerprint"],
        reuse=execution_reuse([], identity_confirmed=False),
        embedder=embedder,
    )
    confirmed = _read_fingerprint(manager)
    if confirmed != payload["db_fingerprint"]:
        raise MigrationApplyDisabled("projection_drift")
    plan = payload.get("embedding_plan") or {}
    with manager.session() as session:
        return Neo4jMigrationRepository().apply(
            session,
            actions,
            permit_live=True,
            expected_db_fingerprint=confirmed,
            embedding_model=str(plan.get("embedding_model") or MODEL_ID),
            embedding_revision=str(local["local_commit"]),
            embedding_dimension=int(plan.get("embedding_dimension") or EMBEDDING_DIM),
            chunking_strategy=str(plan.get("chunking_strategy") or "structure"),
        )
