"""Vector store protocol.

The retriever only ever sees this interface, so the backend (local file, Qdrant,
pgvector) is a deployment decision rather than a code change.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


@dataclass
class VectorRecord:
    id: str
    vector: list[float]
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class ScoredRecord:
    id: str
    score: float
    payload: dict[str, Any]


@runtime_checkable
class VectorStore(Protocol):
    name: str

    async def ensure_ready(self, dim: int) -> None: ...

    async def upsert(self, records: list[VectorRecord]) -> None: ...

    async def search(
        self,
        vector: list[float],
        *,
        top_k: int,
        tier: str | None = None,
    ) -> list[ScoredRecord]: ...

    async def count(self) -> int: ...

    async def clear(self) -> None: ...

    async def current_dim(self) -> int | None:
        """Dimensionality of the vectors already stored, if any.

        Used to detect an index built with a different embedding model, which
        would otherwise fail at query time on a shape mismatch.
        """
        ...
