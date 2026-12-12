#!/usr/bin/env python3
"""Post-ingest vector and graph smoke checks (no LLM)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import numpy as np

from app.config import get_settings
from app.database import Neo4jManager
from app.embedding import encode_texts
from app.ingestion.neo4j_schema import VECTOR_INDEX_NAME, VECTOR_DIM

DEFAULT_QUERY = "포트폴리오 프로젝트 경험"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Retrieval smoke test")
    parser.add_argument("--query", default=DEFAULT_QUERY)
    parser.add_argument("--top-k", type=int, default=5)
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    get_settings.cache_clear()
    manager = Neo4jManager(get_settings())
    manager.connect()

    report: dict = {}
    try:
        with manager.session() as session:
            report["counts"] = {
                "notes": session.run("MATCH (n:Note) RETURN count(n) AS c").single()["c"],
                "chunks": session.run("MATCH (c:Chunk) RETURN count(c) AS c").single()["c"],
                "has_chunk": session.run(
                    "MATCH ()-[r:HAS_CHUNK]->() RETURN count(r) AS c"
                ).single()["c"],
                "semantic_relations": session.run(
                    "MATCH ()-[r]->() WHERE type(r) <> 'HAS_CHUNK' RETURN count(r) AS c"
                ).single()["c"],
            }

            indexes = [
                dict(r)
                for r in session.run(
                    "SHOW INDEXES YIELD name, type, state, properties "
                    "WHERE name = $name",
                    name=VECTOR_INDEX_NAME,
                )
            ]
            report["vector_index"] = indexes

            dim_row = session.run(
                "MATCH (c:Chunk) WHERE c.embedding IS NOT NULL "
                "RETURN size(c.embedding) AS dim LIMIT 1"
            ).single()
            report["vector_dim"] = dim_row["dim"] if dim_row else None
            if report["vector_dim"] not in (None, VECTOR_DIM):
                report["vector_dim_warning"] = f"expected {VECTOR_DIM}"

            query_vector = encode_texts([args.query])[0].tolist()
            hits = session.run(
                f"""
                CALL db.index.vector.queryNodes($index_name, $top_k, $embedding)
                YIELD node, score
                RETURN node.id AS chunk_id, node.note_id AS note_id, score
                ORDER BY score DESC
                """,
                index_name=VECTOR_INDEX_NAME,
                top_k=args.top_k,
                embedding=query_vector,
            )
            top = [dict(h) for h in hits]
            report["vector_search"] = top

            one_hop = []
            for item in top[:3]:
                nid = item.get("note_id")
                if not nid:
                    continue
                rels = session.run(
                    """
                    MATCH (n:Note {id: $nid})-[r]-(m:Note)
                    RETURN type(r) AS rel_type, m.id AS neighbor_id
                    LIMIT 10
                    """,
                    nid=nid,
                )
                one_hop.append({"note_id": nid, "neighbors": [dict(r) for r in rels]})
            report["one_hop"] = one_hop
    finally:
        manager.close()

    print(json.dumps(report, indent=2, ensure_ascii=False))
    ok = bool(report.get("counts", {}).get("chunks"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())