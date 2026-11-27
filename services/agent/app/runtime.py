"""Composition root.

One place where the concrete implementations are wired together, so routers
depend on an interface-ish container rather than importing singletons directly.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .agent.orchestrator import Orchestrator
from .config import Settings, get_settings
from .llm.client import LLMClient
from .rag.embeddings import Embedder
from .rag.index import IngestReport, ingest_corpus
from .rag.retriever import Retriever
from .rag.store import VectorStore, build_store
from .session.store import SessionStore
from .tools.base import ToolRegistry
from .tools.builtin import build_registry

CORPUS_DIR = Path(__file__).resolve().parents[1] / "data" / "policies"


@dataclass
class Runtime:
    settings: Settings
    llm: LLMClient
    store: VectorStore
    embedder: Embedder
    retriever: Retriever
    registry: ToolRegistry
    sessions: SessionStore
    orchestrator: Orchestrator
    last_ingest: IngestReport | None = None

    async def ensure_index(self, *, force: bool = False) -> IngestReport | None:
        """Build the index on boot if the store is empty (idempotent)."""
        try:
            probe_dim = 1536 if self.settings.llm_enabled else 512
            await self.store.ensure_ready(probe_dim)
            existing = await self.store.count()
        except Exception:  # noqa: BLE001 - a cold external store is not fatal
            existing = 0
        if existing and not force:
            return self.last_ingest
        self.last_ingest = await ingest_corpus(
            settings=self.settings,
            store=self.store,
            embedder=self.embedder,
            corpus_dir=CORPUS_DIR,
            reset=True,
        )
        return self.last_ingest


def build_runtime(settings: Settings | None = None) -> Runtime:
    settings = settings or get_settings()
    llm = LLMClient(settings)
    store = build_store(settings)
    embedder = Embedder(settings, llm)
    retriever = Retriever(settings, store, embedder, llm)
    registry = build_registry()
    sessions = SessionStore(settings.session_ttl_seconds, settings.max_sessions)
    orchestrator = Orchestrator(
        settings=settings, llm=llm, retriever=retriever, registry=registry
    )
    return Runtime(
        settings=settings,
        llm=llm,
        store=store,
        embedder=embedder,
        retriever=retriever,
        registry=registry,
        sessions=sessions,
        orchestrator=orchestrator,
    )
