from __future__ import annotations

from ...config import Settings
from .base import ScoredRecord, VectorRecord, VectorStore
from .local import LocalVectorStore
from .qdrant import QdrantVectorStore

__all__ = [
    "ScoredRecord",
    "VectorRecord",
    "VectorStore",
    "LocalVectorStore",
    "QdrantVectorStore",
    "build_store",
]


def build_store(settings: Settings) -> VectorStore:
    if settings.vector_backend == "qdrant":
        return QdrantVectorStore(
            settings.qdrant_url, settings.qdrant_api_key, settings.qdrant_collection
        )
    if settings.vector_backend == "pgvector":  # pragma: no cover - opt-in path
        raise NotImplementedError(
            "pgvector adapter is not bundled; implement VectorStore against your DSN "
            "or use VECTOR_BACKEND=local|qdrant"
        )
    return LocalVectorStore(settings.vector_index_path)
