"""Health, index management and demo-support endpoints."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, Query, Request

router = APIRouter(tags=["ops"])

CUSTOMERS_PATH = Path(__file__).resolve().parents[2] / "data" / "customers.json"


@router.get("/health")
async def health(request: Request):  # type: ignore[no-untyped-def]
    runtime = request.app.state.runtime
    try:
        indexed = await runtime.store.count()
        store_ok = True
    except Exception as exc:  # noqa: BLE001
        indexed, store_ok = 0, False
        request.app.state.store_error = str(exc)

    effective_floor, effective_answer = runtime.retriever.thresholds
    return {
        "status": "ok" if store_ok else "degraded",
        "environment": runtime.settings.environment,
        "model": runtime.settings.resolved_chat_model,
        "realtime_model": runtime.settings.realtime_model,
        "llm_provider": runtime.settings.llm_provider,
        "llm_configured": runtime.settings.llm_enabled,
        "voice_enabled": runtime.settings.voice_enabled,
        "embedding_provider": runtime.embedder.provider,
        "vector_backend": runtime.store.name,
        "indexed_chunks": indexed,
        "active_sessions": runtime.sessions.count(),
        "guardrails": {
            # Effective values for the active embedding provider.
            "confidence_floor": effective_floor,
            "answer_threshold": effective_answer,
            "calibrated_for": runtime.embedder.provider,
            "overridden": runtime.settings.confidence_floor is not None
            or runtime.settings.confidence_answer_threshold is not None,
            "grounding_verifier": runtime.settings.enable_grounding_verifier,
            "grounding_min_score": runtime.settings.grounding_min_score,
        },
        "last_ingest": (
            {
                "documents": runtime.last_ingest.documents,
                "chunks": runtime.last_ingest.chunks,
                "dim": runtime.last_ingest.dim,
                "provider": runtime.last_ingest.provider,
                "duration_ms": runtime.last_ingest.duration_ms,
            }
            if runtime.last_ingest
            else None
        ),
    }


@router.post("/api/admin/reindex")
async def reindex(request: Request):  # type: ignore[no-untyped-def]
    report = await request.app.state.runtime.ensure_index(force=True)
    return {
        "documents": report.documents,
        "chunks": report.chunks,
        "dim": report.dim,
        "provider": report.provider,
        "backend": report.backend,
        "duration_ms": report.duration_ms,
        "usage": report.usage.model_dump(),
    }


@router.get("/api/kb/search")
async def kb_search(
    request: Request,
    q: str = Query(min_length=2),
    tier: str | None = None,
):  # type: ignore[no-untyped-def]
    """Direct retrieval probe — useful for tuning thresholds and for the demo."""
    outcome = await request.app.state.runtime.retriever.retrieve(q, tier=tier)
    return {
        "query": outcome.query,
        "latency_ms": outcome.latency_ms,
        "confidence": outcome.confidence.model_dump(),
        "chunks": [c.model_dump() for c in outcome.chunks],
    }


@router.get("/api/demo/customers")
async def demo_customers():  # type: ignore[no-untyped-def]
    """Seeded accounts, so the UI can offer one-click personas."""
    raw = json.loads(CUSTOMERS_PATH.read_text(encoding="utf-8"))
    return {
        "customers": [
            {
                "customer_id": c["customer_id"],
                "name": c["name"],
                "email": c["email"],
                "company": c["company"],
                "tier": c["tier"],
                "contract_status": c["contract_status"],
                "plan": c["plan"],
            }
            for c in raw["customers"]
        ]
    }
