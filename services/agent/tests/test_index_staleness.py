from __future__ import annotations

import pytest

from app.rag.store.base import VectorRecord


@pytest.mark.asyncio
async def test_local_store_reports_its_dimension(runtime) -> None:
    assert await runtime.store.current_dim() == 512


@pytest.mark.asyncio
async def test_empty_store_has_no_dimension(runtime) -> None:
    await runtime.store.clear()
    assert await runtime.store.current_dim() is None


@pytest.mark.asyncio
async def test_matching_dimension_skips_rebuild(runtime) -> None:
    before = await runtime.store.count()
    runtime.last_ingest = None
    assert await runtime.ensure_index() is None  # returned cached (no rebuild)
    assert await runtime.store.count() == before


@pytest.mark.asyncio
async def test_stale_dimension_triggers_a_rebuild(runtime) -> None:
    """An index left over from a different embedding model must be rebuilt.

    Regression test: an index built offline (512-d) survived a restart with a
    real API key (1536-d) and blew up on the first query instead of reindexing.
    """
    await runtime.store.clear()
    await runtime.store.upsert(
        [VectorRecord(id="stale", vector=[0.1] * 99, payload={"text": "stale"})]
    )
    assert await runtime.store.current_dim() == 99

    report = await runtime.ensure_index()

    assert report is not None, "a stale index should have been rebuilt"
    assert report.chunks > 1
    assert await runtime.store.current_dim() == 512
