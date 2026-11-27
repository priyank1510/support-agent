from __future__ import annotations

from pathlib import Path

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
    return LocalVectorStore(_resolve_index_path(settings.vector_index_path))


#: services/agent — the service root, regardless of the process's cwd.
SERVICE_ROOT = Path(__file__).resolve().parents[3]


def _resolve_index_path(configured: str) -> Path:
    """Resolve a relative index path against the service root, not the cwd.

    Serverless runtimes invoke the app from an arbitrary working directory, so
    a relative path like `./.index/kb.json` would otherwise land somewhere
    different (and usually read-only) in production than in development.
    """
    path = Path(configured).expanduser()
    return path if path.is_absolute() else SERVICE_ROOT / path
