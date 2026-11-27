from __future__ import annotations

import pytest

from app.schemas import RetrievedChunk


def _chunk(score: float) -> RetrievedChunk:
    return RetrievedChunk(
        id=f"c{score}", doc_id="d", title="T", text="x", score=score
    )


@pytest.mark.asyncio
async def test_empty_retrieval_is_out_of_scope(runtime) -> None:
    report = runtime.retriever.score([])
    assert report.verdict == "out_of_scope"
    assert report.supporting_chunks == 0


@pytest.mark.asyncio
async def test_verdicts_follow_the_thresholds(runtime) -> None:
    floor, answer = runtime.retriever.thresholds
    assert runtime.retriever.score([_chunk(floor - 0.01)]).verdict == "out_of_scope"
    assert runtime.retriever.score([_chunk((floor + answer) / 2)]).verdict == "weak"
    assert runtime.retriever.score([_chunk(answer + 0.05)]).verdict == "grounded"


@pytest.mark.asyncio
async def test_tier_gating_hides_enterprise_passages(runtime) -> None:
    query = "dedicated single tenant environment goodwill credit CSM"
    starter = await runtime.retriever.retrieve(query, tier="starter")
    enterprise = await runtime.retriever.retrieve(query, tier="enterprise")

    assert all(c.doc_id != "enterprise-playbook" for c in starter.chunks)
    assert any(c.doc_id == "enterprise-playbook" for c in enterprise.chunks)


@pytest.mark.asyncio
async def test_pro_tier_cannot_see_enterprise_only_docs(runtime) -> None:
    outcome = await runtime.retriever.retrieve("renewal motion", tier="pro")
    assert all(c.doc_id != "enterprise-playbook" for c in outcome.chunks)


@pytest.mark.asyncio
async def test_unverified_callers_only_see_public_docs(runtime) -> None:
    # `free` is the tier applied before identity verification.
    outcome = await runtime.retriever.retrieve("incident handling", tier="free")
    restricted = {"enterprise-playbook", "security-privacy", "troubleshooting-sync"}
    assert all(c.doc_id not in restricted for c in outcome.chunks)


@pytest.mark.asyncio
async def test_grounding_verifier_fails_open_when_disabled(runtime) -> None:
    score, reason, _ = await runtime.retriever.verify_grounding(
        draft="anything", chunks=[]
    )
    assert score == 1.0
    assert "disabled" in reason
