from __future__ import annotations

import re
from dataclasses import dataclass

from app.ingestion.schemas import ChunkRecord, ChunkStrategyName, NoteRecord

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_PARAGRAPH_SPLIT = re.compile(r"\n\s*\n+")
_MARKDOWN_HEADING = re.compile(r"^(#{2,3})\s+(.+)$", re.MULTILINE)


@dataclass
class ChunkingResult:
    chunks: list[ChunkRecord]
    split_note_ids: list[str]
    strategy: ChunkStrategyName


def _compose_note_text(note: NoteRecord) -> str:
    return f"{note.title.strip()}\n\n{note.text.strip()}".strip()


def chunk_notes_markdown_headings(notes: list[NoteRecord]) -> ChunkingResult:
    chunks: list[ChunkRecord] = []
    split_ids: list[str] = []

    for note in notes:
        body = note.text.strip()
        matches = list(_MARKDOWN_HEADING.finditer(body))
        if not matches:
            chunks.append(
                ChunkRecord(
                    id=f"{note.id}::chunk-0",
                    note_id=note.id,
                    text=_compose_note_text(note),
                    chunk_index=0,
                    title=note.title,
                )
            )
            continue

        split_ids.append(note.id)
        sections: list[tuple[str, str]] = []
        if matches[0].start() > 0:
            lead = body[: matches[0].start()].strip()
            if lead:
                sections.append((note.title, lead))

        for idx, match in enumerate(matches):
            heading = match.group(2).strip()
            start = match.end()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(body)
            section_body = body[start:end].strip()
            sections.append((f"{note.title} — {heading}", section_body))

        for idx, (heading, section_text) in enumerate(sections):
            if not section_text:
                continue
            chunks.append(
                ChunkRecord(
                    id=f"{note.id}::chunk-{idx}",
                    note_id=note.id,
                    text=f"{heading}\n\n{section_text}".strip(),
                    chunk_index=idx,
                    title=heading,
                )
            )

    return ChunkingResult(
        chunks=chunks, split_note_ids=split_ids, strategy="markdown_headings"
    )


def chunk_notes_structure(notes: list[NoteRecord]) -> ChunkingResult:
    chunks: list[ChunkRecord] = []
    for note in notes:
        chunks.append(
            ChunkRecord(
                id=f"{note.id}::chunk-0",
                note_id=note.id,
                text=_compose_note_text(note),
                chunk_index=0,
                title=note.title,
            )
        )
    return ChunkingResult(chunks=chunks, split_note_ids=[], strategy="structure")


def _recursive_token_chunks(
    text: str,
    *,
    max_tokens: int,
    overlap: int,
    encode,
    decode,
) -> list[str]:
    token_ids = encode(text)
    if len(token_ids) <= max_tokens:
        return [text]

    parts = _PARAGRAPH_SPLIT.split(text)
    segments: list[str] = []
    for part in parts:
        if not part.strip():
            continue
        sub = _SENTENCE_SPLIT.split(part.strip())
        segments.extend(s.strip() for s in sub if s.strip())

    if not segments:
        raise ValueError("unable_to_split_without_truncate")

    chunks: list[str] = []
    current: list[str] = []
    for seg in segments:
        candidate = " ".join(current + [seg])
        if len(encode(candidate)) <= max_tokens:
            current.append(seg)
            continue
        if current:
            chunks.append(" ".join(current))
            current = [seg]
        else:
            seg_tokens = encode(seg)
            if len(seg_tokens) > max_tokens:
                raise ValueError("single_segment_exceeds_max_tokens")
            current = [seg]
    if current:
        chunks.append(" ".join(current))

    final: list[str] = []
    stride = max(1, max_tokens - overlap)
    for chunk_text in chunks:
        ids = encode(chunk_text)
        if len(ids) <= max_tokens:
            final.append(chunk_text)
            continue
        start = 0
        while start < len(ids):
            window = ids[start : start + max_tokens]
            if not window:
                break
            final.append(decode(window))
            if start + max_tokens >= len(ids):
                break
            start += stride
    return final


def chunk_notes_recursive(
    notes: list[NoteRecord],
    *,
    strategy: ChunkStrategyName,
    encode,
    decode,
) -> ChunkingResult:
    if strategy == "recursive_128_20":
        max_tokens, overlap = 128, 20
    elif strategy == "recursive_256_40":
        max_tokens, overlap = 256, 40
    else:
        raise ValueError(f"not_recursive_strategy: {strategy}")

    chunks: list[ChunkRecord] = []
    split_ids: list[str] = []

    for note in notes:
        text = _compose_note_text(note)
        token_len = len(encode(text))
        if token_len <= max_tokens:
            chunks.append(
                ChunkRecord(
                    id=f"{note.id}::chunk-0",
                    note_id=note.id,
                    text=text,
                    chunk_index=0,
                    title=note.title,
                )
            )
            continue

        split_ids.append(note.id)
        pieces = _recursive_token_chunks(
            text,
            max_tokens=max_tokens,
            overlap=overlap,
            encode=encode,
            decode=decode,
        )
        for idx, piece in enumerate(pieces):
            chunks.append(
                ChunkRecord(
                    id=f"{note.id}::chunk-{idx}",
                    note_id=note.id,
                    text=piece,
                    chunk_index=idx,
                    title=note.title,
                )
            )

    return ChunkingResult(chunks=chunks, split_note_ids=split_ids, strategy=strategy)


def apply_chunk_strategy(
    notes: list[NoteRecord],
    strategy: ChunkStrategyName,
    *,
    encode=None,
    decode=None,
) -> ChunkingResult:
    if strategy == "structure":
        return chunk_notes_structure(notes)
    if strategy == "markdown_headings":
        return chunk_notes_markdown_headings(notes)
    if encode is None or decode is None:
        raise ValueError("tokenizer_required_for_recursive_chunking")
    return chunk_notes_recursive(notes, strategy=strategy, encode=encode, decode=decode)