"""Ingest pipeline: markdown corpus -> chunks -> embeddings -> vector store."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from ..config import Settings
from ..schemas import Usage
from .chunking import Chunk, load_corpus
from .embeddings import Embedder
from .store.base import VectorRecord, VectorStore

BATCH_SIZE = 64


@dataclass
class IngestReport:
    documents: int
    chunks: int
    dim: int
    provider: str
    duration_ms: int
    usage: Usage
    backend: str


async def ingest_corpus(
    *,
    settings: Settings,
    store: VectorStore,
    embedder: Embedder,
    corpus_dir: Path,
    reset: bool = True,
) -> IngestReport:
    started = time.perf_counter()
    chunks: list[Chunk] = load_corpus(
        corpus_dir,
        target_tokens=settings.chunk_target_tokens,
        overlap_tokens=settings.chunk_overlap_tokens,
    )
    if not chunks:
        raise ValueError(f"no markdown documents found under {corpus_dir}")

    usage = Usage()
    vectors: list[list[float]] = []
    dim = 0
    provider = embedder.provider
    for start in range(0, len(chunks), BATCH_SIZE):
        batch = chunks[start : start + BATCH_SIZE]
        result = await embedder.embed([c.text for c in batch])
        vectors.extend(result.vectors)
        usage = usage.merge(result.usage)
        dim = result.dim
        provider = result.provider

    await store.ensure_ready(dim)
    if reset:
        await store.clear()
    await store.upsert(
        [
            VectorRecord(id=chunk.id, vector=vector, payload=chunk.to_dict())
            for chunk, vector in zip(chunks, vectors)
        ]
    )

    return IngestReport(
        documents=len({c.doc_id for c in chunks}),
        chunks=len(chunks),
        dim=dim,
        provider=provider,
        duration_ms=int((time.perf_counter() - started) * 1000),
        usage=usage,
        backend=store.name,
    )
