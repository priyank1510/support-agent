from __future__ import annotations

import pytest

from app.errors import ToolFailed
from app.schemas import new_id
from app.session.store import Session
from app.tools.base import ToolContext


@pytest.fixture
def ctx(runtime):
    session = Session(id=new_id("sess"))
    return ToolContext(
        session=session, settings=runtime.settings, retriever=runtime.retriever
    )


@pytest.mark.asyncio
async def test_identity_is_required_before_account_tools(runtime, ctx) -> None:
    with pytest.raises(ToolFailed):
        await runtime.registry.execute("get_account_entitlements", {}, ctx)


@pytest.mark.asyncio
async def test_verify_identity_populates_the_session(runtime, ctx) -> None:
    data, _ = await runtime.registry.execute(
        "verify_customer_identity", {"identifier": "dana@brightloom.io"}, ctx
    )
    assert data["verified"] is True
    assert ctx.session.tier == "pro"
    assert ctx.session.identity_verified is True


@pytest.mark.asyncio
async def test_unknown_identifier_does_not_leak_existence(runtime, ctx) -> None:
    data, _ = await runtime.registry.execute(
        "verify_customer_identity", {"identifier": "nobody@example.com"}, ctx
    )
    assert data["verified"] is False
    assert ctx.session.identity_verified is False


@pytest.mark.asyncio
async def test_full_three_step_chain(runtime, ctx) -> None:
    await runtime.registry.execute(
        "verify_customer_identity", {"identifier": "dana@brightloom.io"}, ctx
    )
    entitlements, _ = await runtime.registry.execute(
        "get_account_entitlements", {}, ctx
    )
    assert entitlements["entitlements"]["refund_auto_approve_limit_usd"] == 200.0

    kb, _ = await runtime.registry.execute(
        "search_support_knowledge_base", {"query": "duplicate charge refund"}, ctx
    )
    assert "confidence" in kb

    refund, _ = await runtime.registry.execute(
        "issue_refund",
        {"amount_usd": 158.0, "charge_id": "CH-88290", "reason": "duplicate charge"},
        ctx,
    )
    assert refund["approved"] is True
    assert refund["duplicate_charge_override"] is True
    assert refund["refund_id"].startswith("RF-")


@pytest.mark.asyncio
async def test_refund_above_tier_limit_is_denied(runtime, ctx) -> None:
    await runtime.registry.execute(
        "verify_customer_identity", {"identifier": "dana@brightloom.io"}, ctx
    )
    result, _ = await runtime.registry.execute(
        "issue_refund", {"amount_usd": 900.0, "reason": "unhappy"}, ctx
    )
    assert result["approved"] is False
    assert result["denial_code"] == "exceeds_limit"
    assert result["requires_human_approval"] is True


@pytest.mark.asyncio
async def test_past_due_contract_blocks_refunds(runtime, ctx) -> None:
    await runtime.registry.execute(
        "verify_customer_identity", {"identifier": "marcus@fernwork.co"}, ctx
    )
    result, _ = await runtime.registry.execute(
        "issue_refund", {"amount_usd": 10.0, "reason": "goodwill"}, ctx
    )
    assert result["approved"] is False
    assert result["denial_code"] == "contract_status"


@pytest.mark.asyncio
async def test_free_tier_is_never_auto_refunded(runtime, ctx) -> None:
    await runtime.registry.execute(
        "verify_customer_identity", {"identifier": "sam@tinyfox.dev"}, ctx
    )
    result, _ = await runtime.registry.execute(
        "issue_refund", {"amount_usd": 5.0, "reason": "mistake"}, ctx
    )
    assert result["approved"] is False
    assert result["denial_code"] in {"contract_status", "tier_not_eligible"}


@pytest.mark.asyncio
async def test_field_update_respects_tier_permissions(runtime, ctx) -> None:
    await runtime.registry.execute(
        "verify_customer_identity", {"identifier": "marcus@fernwork.co"}, ctx
    )
    blocked, _ = await runtime.registry.execute(
        "update_account_field",
        {"field": "billing_email", "value": "new@fernwork.co"},
        ctx,
    )
    assert blocked["updated"] is False

    ok, _ = await runtime.registry.execute(
        "update_account_field",
        {"field": "notification_email", "value": "alerts@fernwork.co"},
        ctx,
    )
    assert ok["updated"] is True


@pytest.mark.asyncio
async def test_escalation_ticket_is_structured(runtime, ctx) -> None:
    data, _ = await runtime.registry.execute(
        "create_escalation_ticket",
        {
            "reason": "no_grounded_support",
            "summary": "Customer asked about tax treatment.",
            "customer_ask": "Is this capex or opex?",
            "severity": "sev3",
        },
        ctx,
    )
    assert data["ticket_id"].startswith("ESC-")
    assert data["severity"] == "sev3"
    assert ctx.session.escalation_ticket_ids == [data["ticket_id"]]


@pytest.mark.asyncio
async def test_fault_injection_fails_once_then_recovers(runtime, ctx) -> None:
    await runtime.registry.execute(
        "verify_customer_identity", {"identifier": "dana@brightloom.io"}, ctx
    )
    ctx.simulate = "tool_failure"
    with pytest.raises(ToolFailed):
        await runtime.registry.execute("get_account_entitlements", {}, ctx)
    data, _ = await runtime.registry.execute("get_account_entitlements", {}, ctx)
    assert data["tier"] == "pro"
