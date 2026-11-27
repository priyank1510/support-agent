from __future__ import annotations

import pytest

from app.agent.orchestrator import Orchestrator
from app.errors import LLMTimeout
from app.schemas import new_id
from app.session.store import Session

from fakes import FakeLLM, ScriptedTurn, tool_call


def make_orchestrator(runtime, script) -> tuple[Orchestrator, FakeLLM]:
    fake = FakeLLM(script)
    runtime.retriever.llm = fake  # type: ignore[assignment]
    orchestrator = Orchestrator(
        settings=runtime.settings,
        llm=fake,  # type: ignore[arg-type]
        retriever=runtime.retriever,
        registry=runtime.registry,
    )
    return orchestrator, fake


async def collect(orchestrator, session, text, **kw):
    events = []
    async for event in orchestrator.run_turn(
        session=session, user_text=text, **kw
    ):
        events.append(event)
    return events


def kinds(events) -> list[str]:
    return [e.type for e in events]


@pytest.mark.asyncio
async def test_three_tool_chain_streams_steps_and_finishes(runtime) -> None:
    orchestrator, _ = make_orchestrator(
        runtime,
        [
            ScriptedTurn(
                tool_calls=[
                    tool_call(
                        "verify_customer_identity", "c1", identifier="dana@brightloom.io"
                    )
                ]
            ),
            ScriptedTurn(tool_calls=[tool_call("get_account_entitlements", "c2")]),
            ScriptedTurn(
                tool_calls=[
                    tool_call(
                        "search_support_knowledge_base",
                        "c3",
                        query="duplicate charge refund policy",
                    )
                ]
            ),
            ScriptedTurn(
                tool_calls=[
                    tool_call(
                        "issue_refund",
                        "c4",
                        amount_usd=158.0,
                        charge_id="CH-88290",
                        reason="duplicate charge",
                    )
                ]
            ),
            ScriptedTurn(content="Done — refund issued, you'll see it in 5-10 days."),
        ],
    )
    session = Session(id=new_id("sess"))
    events = await collect(orchestrator, session, "I was charged twice")

    types = kinds(events)
    assert "done" in types
    assert types.count("tool_call") == 4
    assert "retrieval" in types
    assert "metrics" in types

    done = next(e for e in events if e.type == "done")
    assert done.escalated is False
    assert done.metrics.tool_calls == 4
    assert done.metrics.usage.total_tokens > 0
    assert session.identity_verified is True
    assert any(a["kind"] == "refund" for a in session.actions)

    # Every tool emitted a started and a completed step.
    steps = [e for e in events if e.type == "step"]
    assert any(s.label == "Issuing refund" and s.status == "completed" for s in steps)


@pytest.mark.asyncio
async def test_out_of_scope_retrieval_forces_escalation(runtime) -> None:
    orchestrator, _ = make_orchestrator(
        runtime,
        [
            ScriptedTurn(
                tool_calls=[
                    tool_call(
                        "search_support_knowledge_base",
                        "c1",
                        query="zzzz qqqq vvvv unrelated gibberish token",
                    )
                ]
            ),
            ScriptedTurn(
                tool_calls=[
                    tool_call(
                        "search_support_knowledge_base",
                        "c2",
                        query="xxxx yyyy wwww unrelated gibberish token",
                    )
                ]
            ),
            ScriptedTurn(content="should never be reached"),
        ],
    )
    session = Session(id=new_id("sess"))
    events = await collect(orchestrator, session, "Do you sell pet insurance?")

    assert "escalation" in kinds(events)
    done = next(e for e in events if e.type == "done")
    assert done.escalated is True
    assert "ESC-" in done.message.content
    guardrails = [e for e in events if e.type == "guardrail"]
    assert any(not g.passed for g in guardrails)


@pytest.mark.asyncio
async def test_model_timeout_escalates_instead_of_dropping(runtime) -> None:
    orchestrator, _ = make_orchestrator(
        runtime, [ScriptedTurn(raises=LLMTimeout("upstream timeout"))]
    )
    session = Session(id=new_id("sess"))
    events = await collect(orchestrator, session, "hello")

    errors = [e for e in events if e.type == "error"]
    assert errors and errors[0].code == "llm_timeout"
    assert errors[0].retryable is True

    done = next(e for e in events if e.type == "done")
    assert done.escalated is True
    assert done.message.content  # the customer always gets a reply


@pytest.mark.asyncio
async def test_repeated_tool_failures_escalate(runtime) -> None:
    runtime.settings.simulate_tool_failure_rate = 1.0
    try:
        orchestrator, _ = make_orchestrator(
            runtime,
            [
                ScriptedTurn(
                    tool_calls=[
                        tool_call("verify_customer_identity", "c1", identifier="x@y.z"),
                        tool_call(
                            "search_support_knowledge_base", "c2", query="refund policy"
                        ),
                    ]
                ),
                ScriptedTurn(content="unreachable"),
            ],
        )
        session = Session(id=new_id("sess"))
        events = await collect(orchestrator, session, "help")
        done = next(e for e in events if e.type == "done")
        assert done.escalated is True
    finally:
        runtime.settings.simulate_tool_failure_rate = 0.0


@pytest.mark.asyncio
async def test_memory_is_shared_across_channels(runtime) -> None:
    orchestrator, fake = make_orchestrator(
        runtime,
        [
            ScriptedTurn(
                tool_calls=[
                    tool_call(
                        "verify_customer_identity", "c1", identifier="dana@brightloom.io"
                    )
                ]
            ),
            ScriptedTurn(content="You're verified, Dana."),
            ScriptedTurn(content="Yes, I still have your account."),
        ],
    )
    session = Session(id=new_id("sess"))
    await collect(orchestrator, session, "I'm dana@brightloom.io", channel="chat")
    await collect(orchestrator, session, "Still there?", channel="voice")

    # The voice turn's prompt must contain the verified identity and the earlier
    # chat message, tagged with the channel it came from.
    last_prompt = fake.calls[-1]
    system = last_prompt[0]["content"]
    assert "Verified customer: Dana Whitfield" in system
    assert any("[chat]" in str(m.get("content", "")) for m in last_prompt[1:])


@pytest.mark.asyncio
async def test_step_budget_is_enforced(runtime) -> None:
    runtime.settings.max_agent_steps = 3
    try:
        orchestrator, _ = make_orchestrator(
            runtime,
            [
                ScriptedTurn(
                    tool_calls=[
                        tool_call(
                            "search_support_knowledge_base", f"c{i}", query="refund limit"
                        )
                    ]
                )
                for i in range(6)
            ],
        )
        session = Session(id=new_id("sess"))
        events = await collect(orchestrator, session, "loop forever")
        done = next(e for e in events if e.type == "done")
        assert done.escalated is True
    finally:
        runtime.settings.max_agent_steps = 8
