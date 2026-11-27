"""File-backed cosine-similarity store.

Default backend: zero infrastructure, deterministic, and fast enough for a
corpus of this size (brute force over a few hundred vectors is microseconds).
It implements the same `VectorStore` protocol as Qdrant, so promoting a
deployment to a managed vector DB is an env-var change.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import numpy as np

from .base import ScoredRecord, VectorRecord, VectorStore


class LocalVectorStore(VectorStore):
    name = "local"

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._ids: list[str] = []
        self._payloads: list[dict[str, Any]] = []
        self._matrix: np.ndarray | None = None
        self._lock = asyncio.Lock()
        self._loaded = False

    # -- persistence ------------------------------------------------------
    async def ensure_ready(self, dim: int) -> None:
        if self._loaded:
            return
        async with self._lock:
            if self._loaded:
                return
            if self.path.exists():
                try:
                    blob = json.loads(self.path.read_text(encoding="utf-8"))
                    self._ids = blob["ids"]
                    self._payloads = blob["payloads"]
                    self._matrix = np.asarray(blob["vectors"], dtype=np.float32)
                except (json.JSONDecodeError, KeyError, ValueError):
                    self._ids, self._payloads, self._matrix = [], [], None
            self._loaded = True

    async def _persist(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        blob = {
            "ids": self._ids,
            "payloads": self._payloads,
            "vectors": [] if self._matrix is None else self._matrix.tolist(),
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(blob), encoding="utf-8")
        tmp.replace(self.path)

    # -- writes -----------------------------------------------------------
    async def upsert(self, records: list[VectorRecord]) -> None:
        if not records:
            return
        async with self._lock:
            index = {rid: i for i, rid in enumerate(self._ids)}
            vectors = (
                [] if self._matrix is None else [row for row in self._matrix]
            )
            for rec in records:
                vec = _normalise(np.asarray(rec.vector, dtype=np.float32))
                if rec.id in index:
                    i = index[rec.id]
                    vectors[i] = vec
                    self._payloads[i] = rec.payload
                else:
                    index[rec.id] = len(self._ids)
                    self._ids.append(rec.id)
                    self._payloads.append(rec.payload)
                    vectors.append(vec)
            self._matrix = np.vstack(vectors) if vectors else None
            await self._persist()

    async def clear(self) -> None:
        async with self._lock:
            self._ids, self._payloads, self._matrix = [], [], None
            await self._persist()

    # -- reads ------------------------------------------------------------
    async def search(
        self,
        vector: list[float],
        *,
        top_k: int,
        tier: str | None = None,
    ) -> list[ScoredRecord]:
        if self._matrix is None or not self._ids:
            return []
        query = _normalise(np.asarray(vector, dtype=np.float32))
        scores = self._matrix @ query

        allowed: list[int]
        if tier:
            tier_l = tier.lower()
            allowed = [
                i
                for i, p in enumerate(self._payloads)
                if _tier_ok(p.get("tier_scope"), tier_l)
            ]
        else:
            allowed = list(range(len(self._ids)))
        if not allowed:
            return []

        subset = np.asarray(allowed)
        subset_scores = scores[subset]
        k = min(top_k, len(subset))
        top = subset[np.argsort(-subset_scores)[:k]]
        return [
            ScoredRecord(
                id=self._ids[i],
                score=float(scores[i]),
                payload=self._payloads[i],
            )
            for i in top
        ]

    async def count(self) -> int:
        return len(self._ids)

    async def current_dim(self) -> int | None:
        if self._matrix is None or self._matrix.size == 0:
            return None
        return int(self._matrix.shape[1])


def _tier_ok(scope: Any, tier: str) -> bool:
    if not scope:
        return True
    scope_l = [str(s).lower() for s in scope]
    return "all" in scope_l or tier in scope_l


def _normalise(vec: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(vec))
    return vec if norm == 0.0 else vec / norm
