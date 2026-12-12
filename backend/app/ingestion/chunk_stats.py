from __future__ import annotations

import statistics
from dataclasses import dataclass

from app.ingestion.chunking import apply_chunk_strategy, chunk_notes_structure
from app.ingestion.schemas import ChunkStrategyName, NoteRecord


@dataclass
class TokenStats:
    count: int
    min_tokens: int
    max_tokens: int
    mean_tokens: float
    median_tokens: float


@dataclass
class StrategyStats:
    strategy: ChunkStrategyName
    chunk_count: int
    split_document_count: int
    duplicate_token_ratio: float


def compute_token_stats(note_token_lengths: list[int]) -> TokenStats:
    if not note_token_lengths:
        return TokenStats(0, 0, 0, 0.0, 0.0)
    return TokenStats(
        count=len(note_token_lengths),
        min_tokens=min(note_token_lengths),
        max_tokens=max(note_token_lengths),
        mean_tokens=round(statistics.mean(note_token_lengths), 2),
        median_tokens=round(statistics.median(note_token_lengths), 2),
    )


def _duplicate_token_ratio(chunks: list, encode) -> float:
    if not chunks:
        return 0.0
    total = 0
    unique_sets: list[set[int]] = []
    for chunk in chunks:
        tokens = encode(chunk.text)
        total += len(tokens)
        unique_sets.append(set(tokens))
    if len(chunks) < 2:
        return 0.0
    overlap_sum = 0
    for i in range(len(unique_sets)):
        for j in range(i + 1, len(unique_sets)):
            if chunks[i].note_id != chunks[j].note_id:
                continue
            inter = unique_sets[i] & unique_sets[j]
            overlap_sum += len(inter)
    return round(overlap_sum / total, 4) if total else 0.0


def analyze_strategies(
    notes: list[NoteRecord],
    *,
    encode,
    decode,
) -> dict:
    note_lengths = [len(encode(f"{n.title}\n{n.text}")) for n in notes]
    token_stats = compute_token_stats(note_lengths)

    strategies: list[ChunkStrategyName] = [
        "structure",
        "markdown_headings",
        "recursive_128_20",
        "recursive_256_40",
    ]
    strategy_reports: list[StrategyStats] = []
    for name in strategies:
        result = apply_chunk_strategy(notes, name, encode=encode, decode=decode)
        strategy_reports.append(
            StrategyStats(
                strategy=name,
                chunk_count=len(result.chunks),
                split_document_count=len(result.split_note_ids),
                duplicate_token_ratio=_duplicate_token_ratio(result.chunks, encode),
            )
        )

    return {
        "document_count": len(notes),
        "token_distribution": token_stats,
        "strategies": strategy_reports,
    }


def summarize_stats_report(report: dict) -> dict:
    td = report["token_distribution"]
    return {
        "document_count": report["document_count"],
        "token_min": td.min_tokens,
        "token_max": td.max_tokens,
        "token_mean": td.mean_tokens,
        "token_median": td.median_tokens,
        "strategies": [
            {
                "strategy": s.strategy,
                "chunk_count": s.chunk_count,
                "split_document_count": s.split_document_count,
                "duplicate_token_ratio": s.duplicate_token_ratio,
            }
            for s in report["strategies"]
        ],
    }