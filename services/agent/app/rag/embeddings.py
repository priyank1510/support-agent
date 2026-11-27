"""Embedding provider with a deterministic offline fallback.

Production path is OpenAI `text-embedding-3-small` (1536-d). When no API key is
configured the service falls back to a hashed bag-of-ngrams embedding so the
whole stack — ingest, retrieval, confidence scoring, tests — still runs locally.
The fallback is *not* semantically good; it exists so the system degrades into a
usable dev mode instead of failing to boot, and `/health` reports which is live.
"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass

from ..config import Settings
from ..llm.client import LLMClient
from ..schemas import Usage

FALLBACK_DIM = 512
_TOKEN = re.compile(r"[a-z0-9]+")


@dataclass
class EmbeddingResult:
    vectors: list[list[float]]
    usage: Usage
    provider: str
    dim: int


class Embedder:
    def __init__(self, settings: Settings, llm: LLMClient) -> None:
        self.settings = settings
        self.llm = llm

    @property
    def provider(self) -> str:
        return self.settings.llm_provider if self.settings.llm_enabled else "hashed-fallback"

    async def embed(self, texts: list[str]) -> EmbeddingResult:
        if not texts:
            return EmbeddingResult([], Usage(), self.provider, 0)
        if self.settings.llm_enabled:
            vectors, usage = await self.llm.embed(texts, self.settings.resolved_embedding_model)
            return EmbeddingResult(vectors, usage, self.settings.llm_provider, len(vectors[0]))
        vectors = [hashed_embedding(t) for t in texts]
        return EmbeddingResult(vectors, Usage(), "hashed-fallback", FALLBACK_DIM)

    async def embed_one(self, text: str) -> tuple[list[float], Usage]:
        result = await self.embed([text])
        return result.vectors[0], result.usage


def hashed_embedding(text: str, dim: int = FALLBACK_DIM) -> list[float]:
    """Hashed uni+bigram vector with sublinear term weighting."""
    tokens = _TOKEN.findall(text.lower())
    grams = tokens + [f"{a}_{b}" for a, b in zip(tokens, tokens[1:])]
    vec = [0.0] * dim
    for gram in grams:
        h = hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % dim
        sign = 1.0 if h[4] % 2 == 0 else -1.0
        vec[idx] += sign
    for i, value in enumerate(vec):
        if value:
            vec[i] = math.copysign(1.0 + math.log(abs(value)), value)
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]
