#!/usr/bin/env python3
"""Local HybridRAG chat (user-run). Does not print API keys.

Uses the operational policy: only published, managed notes reach the LLM.
``compare_rag.py`` and ``compare_retrieval.py`` remain the evaluation path.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import get_settings
from app.database import Neo4jManager
from app.embedding import encode_texts, ensure_hf_cache_env
from app.ingestion.publication_policy import load_publication_policy
from app.llm.factory import create_llm_provider
from app.rag.service import answer_with_retrieval
from app.retrieval.neo4j_store import Neo4jRetrievalStore
from app.retrieval.operational import operational_retrieval_policy


def main() -> int:
    parser = argparse.ArgumentParser(description="HybridRAG chat (read-only Neo4j)")
    parser.add_argument("--question", required=True)
    parser.add_argument("--trace", action="store_true", help="Include retrieval trace locally")
    args = parser.parse_args()
    ensure_hf_cache_env()
    settings = get_settings()
    if not settings.llm_provider or not settings.llm_model:
        print(json.dumps({"error": "generation_not_configured"}))
        return 1

    manager = Neo4jManager(settings)
    manager.connect()
    try:
        provider = create_llm_provider(settings)
        policy = operational_retrieval_policy(load_publication_policy(None))

        def embed_query(text: str):
            return encode_texts([text])[0]

        with manager.session() as session:
            payload = answer_with_retrieval(
                question=args.question,
                store=Neo4jRetrievalStore(session, operational=True),
                embed_query=embed_query,
                provider=provider,
                model_id=settings.llm_model,
                policy=policy,
                include_trace=args.trace,
            )
    finally:
        manager.close()
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
