"""The agent loop.

An explicit state machine rather than a framework, because the interesting parts
of this problem are the *edges*, and I wanted them legible:

    reason ──tool_calls──► act ──► reason ──► verify ──► finalize
       │                    │                   │
       │                    └─2 failures────────┤
       └──────────────────────out_of_scope──────┴──► escalate ──► finalize

Nodes:
  reason    one streamed LLM call with the tool schemas attached
  act       execute the requested tools, with per-tool timeout + fault injection
  verify    the two confidence guardrails (similarity gate ran during `act`;
            the grounding verifier runs here against the draft)
  escalate  deterministic: open a structured ticket and write the reply from a
            template so a failing model cannot produce a bad handoff
  finalize  commit the assistant message to session memory, emit metrics

Every transition emits a `step` event, which is what the UI's status rail renders.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

from ..config import Settings
from ..errors import AgentError, LLMRateLimited, LLMTimeout
from ..llm.client import ChatChunk, ChatResult, LLMClient
from ..rag.retriever import Retriever
from ..schemas import (
    AgentEvent,
    Channel,
    ConfidenceReport,
    DoneEvent,
    ErrorEvent,
    EscalationEvent,
    GuardrailEvent,
    Message,
    MetricsEvent,
    RetrievalEvent,
    StepEvent,
    TokenEvent,
    ToolCall,
    ToolCallEvent,
    ToolResult,
    ToolResultEvent,
    TraceEvent,
    TraceSpan,
    Usage,
)
from ..session.store import Session
from ..tools.base import ToolContext, ToolRegistry
from .prompts import (
    ESCALATION_TEMPLATE_CHAT,
    ESCALATION_TEMPLATE_VOICE,
    build_system_prompt,
    response_target,
    spoken_ticket,
)
from .state import TurnState

MAX_TOOL_FAILURES = 2
MAX_OUT_OF_SCOPE = 2
PREVIEW_CHARS = 600


class Orchestrator:
    def __init__(
        self,
        *,
        settings: Settings,
        llm: LLMClient,
        retriever: Retriever,
        registry: ToolRegistry,
    ) -> None:
        self.settings = settings
        self.llm = llm
        self.retriever = retriever
        self.registry = registry

    # ------------------------------------------------------------------
    # public entry point
    # ------------------------------------------------------------------
    async def run_turn(
        self,
        *,
        session: Session,
        user_text: str,
        channel: Channel = "chat",
        simulate: str | None = None,
    ) -> AsyncIterator[AgentEvent]:
        state = TurnState(channel=channel)
        session.append(Message(role="user", content=user_text, channel=channel))
        ctx = ToolContext(
            session=session,
            settings=self.settings,
            retriever=self.retriever,
            simulate=simulate,
        )
        state.working_messages = self._history_messages(session, channel)

        try:
            async for event in self._loop(session, state, ctx):
                yield event
        except AgentError as exc:
            async for event in self._handle_fatal(session, state, exc):
                yield event
        except Exception as exc:  # noqa: BLE001 - never leak a traceback to the stream
            async for event in self._handle_fatal(
                session, state, AgentError(f"{type(exc).__name__}: {exc}")
            ):
                yield event

    # ------------------------------------------------------------------
    # state machine
    # ------------------------------------------------------------------
    async def _loop(
        self, session: Session, state: TurnState, ctx: ToolContext
    ) -> AsyncIterator[AgentEvent]:
        while state.node != "done":
            # The budget counts model calls, not state transitions, and only
            # bounds the reasoning loop. `escalate` and `finalize` are terminal
            # and must always run, or an exhausted budget would bounce between
            # them forever.
            if state.node == "reason":
                if state.iterations >= self.settings.max_agent_steps:
                    state.escalation_reason = "step_budget_exhausted"
                    state.node = "escalate"
                else:
                    state.iterations += 1

            if state.node == "reason":
                async for event in self._node_reason(state, ctx):
                    yield event
            elif state.node == "act":
                async for event in self._node_act(state, ctx):
                    yield event
            elif state.node == "verify":
                async for event in self._node_verify(state, ctx):
                    yield event
            elif state.node == "escalate":
                async for event in self._node_escalate(state, ctx):
                    yield event
            elif state.node == "finalize":
                async for event in self._node_finalize(session, state):
                    yield event

    # ------------------------------------------------------------------
    # node: reason
    # ------------------------------------------------------------------
    async def _node_reason(
        self, state: TurnState, ctx: ToolContext
    ) -> AsyncIterator[AgentEvent]:
        step_id = state.next_step_id()
        label = "Thinking" if state.iterations == 1 else "Working out next step"
        yield StepEvent(
            turn_id=state.turn_id, step_id=step_id, label=label, status="started", kind="llm"
        )

        self._simulate_llm_fault(ctx)

        system = build_system_prompt(ctx.session, channel=state.channel)
        messages = [{"role": "system", "content": system}, *state.working_messages]
        allow_stream = self._streaming_allowed(state)
        span_started = time.perf_counter()
        buffered: list[str] = []
        result: ChatResult | None = None

        try:
            async for piece in self.llm.stream(
                messages=messages,
                tools=self.registry.openai_schemas(),
                temperature=self.settings.agent_temperature,
            ):
                if isinstance(piece, ChatChunk):
                    if not piece.content_delta:
                        continue
                    if state.first_token_at is None:
                        state.first_token_at = time.perf_counter()
                    if allow_stream:
                        yield TokenEvent(turn_id=state.turn_id, delta=piece.content_delta)
                    else:
                        buffered.append(piece.content_delta)
                else:
                    result = piece
        except AgentError as exc:
            state.llm_ms += int((time.perf_counter() - span_started) * 1000)
            yield StepEvent(
                turn_id=state.turn_id,
                step_id=step_id,
                label=label,
                status="failed",
                detail=exc.user_message,
                kind="llm",
            )
            yield ErrorEvent(
                turn_id=state.turn_id,
                code=exc.code,
                message=exc.user_message,
                retryable=exc.retryable,
                detail=exc.message,
            )
            # A model failure is recoverable: hand the customer to a human rather
            # than dropping the conversation.
            state.escalation_reason = f"model_failure:{exc.code}"
            state.node = "escalate"
            return

        elapsed = int((time.perf_counter() - span_started) * 1000)
        state.llm_ms += elapsed
        if result is None:
            state.escalation_reason = "model_returned_nothing"
            state.node = "escalate"
            return

        state.add_usage(result.usage)
        text = result.content or ""
        if buffered and not allow_stream:
            text = "".join(buffered)

        yield TraceEvent(
            turn_id=state.turn_id,
            span=TraceSpan(
                name="chat.completion",
                kind="llm",
                duration_ms=elapsed,
                ended_at=int(time.time() * 1000),
                model=result.model,
                usage=result.usage,
                prompt_preview=_preview(system),
                output_preview=_preview(text or json.dumps(result.tool_calls)[:PREVIEW_CHARS]),
                attributes={
                    "streamed_to_client": allow_stream,
                    "tool_calls": [
                        tc.get("function", {}).get("name") for tc in result.tool_calls
                    ],
                    "finish_reason": result.finish_reason,
                    "iteration": state.iterations,
                },
            ),
        )

        if result.tool_calls:
            state.working_messages.append(
                {
                    "role": "assistant",
                    "content": text or None,
                    "tool_calls": result.tool_calls,
                }
            )
            ctx.extras["pending_tool_calls"] = result.tool_calls
            yield StepEvent(
                turn_id=state.turn_id,
                step_id=step_id,
                label=label,
                status="completed",
                detail=f"{len(result.tool_calls)} tool call(s) planned",
                kind="llm",
                duration_ms=elapsed,
            )
            state.node = "act"
            return

        state.draft = text
        state.working_messages.append({"role": "assistant", "content": text})
        yield StepEvent(
            turn_id=state.turn_id,
            step_id=step_id,
            label=label,
            status="completed",
            kind="llm",
            duration_ms=elapsed,
        )
        state.node = "verify"

    def _streaming_allowed(self, state: TurnState) -> bool:
        """Only stream tokens we are already fairly confident we will keep.

        Before any retrieval, or after a `grounded` retrieval, tokens go straight
        to the client for the lowest possible time-to-first-token. After a *weak*
        retrieval the reply is buffered until the grounding verifier clears it, so
        a shaky answer is never shown and then yanked back.
        """
        retrieval = state.last_retrieval
        if retrieval is None:
            return True
        return retrieval.confidence.verdict == "grounded"

    def _simulate_llm_fault(self, ctx: ToolContext) -> None:
        if ctx.simulate == "llm_timeout":
            ctx.simulate = None
            raise LLMTimeout("simulated upstream model timeout")
        if ctx.simulate == "llm_rate_limit":
            ctx.simulate = None
            raise LLMRateLimited("simulated provider rate limit", retry_after=3.0)

    # ------------------------------------------------------------------
    # node: act
    # ------------------------------------------------------------------
    async def _node_act(
        self, state: TurnState, ctx: ToolContext
    ) -> AsyncIterator[AgentEvent]:
        calls: list[dict[str, Any]] = ctx.extras.pop("pending_tool_calls", [])
        if not calls:
            state.node = "verify"
            return

        for raw in calls[: self.settings.max_tool_calls_per_turn]:
            fn = raw.get("function") or {}
            name = fn.get("name") or "unknown"
            call_id = raw.get("id") or f"call_{state.step_index}"
            try:
                args = json.loads(fn.get("arguments") or "{}")
                if not isinstance(args, dict):
                    args = {}
            except json.JSONDecodeError:
                args = {}

            spec_label = name.replace("_", " ").capitalize()
            try:
                spec_label = self.registry.get(name).label
            except AgentError:
                pass

            step_id = state.next_step_id()
            state.tool_calls_made += 1
            yield StepEvent(
                turn_id=state.turn_id,
                step_id=step_id,
                label=spec_label,
                status="started",
                kind="retrieval" if name == "search_support_knowledge_base" else "tool",
                detail=_args_detail(name, args),
            )
            yield ToolCallEvent(
                turn_id=state.turn_id, call=ToolCall(id=call_id, name=name, arguments=args)
            )

            started = time.perf_counter()
            try:
                data, latency = await self.registry.execute(name, args, ctx)
                ok, payload, error = True, data, None
            except AgentError as exc:
                latency = int((time.perf_counter() - started) * 1000)
                ok, payload, error = False, None, exc.to_payload()
                state.tool_failures += 1

            state.tool_ms += latency
            result = ToolResult(
                tool_call_id=call_id,
                name=name,
                ok=ok,
                data=payload,
                error=error,
                latency_ms=latency,
            )
            state.tool_results.append(result)

            yield ToolResultEvent(turn_id=state.turn_id, result=result)
            yield TraceEvent(
                turn_id=state.turn_id,
                span=TraceSpan(
                    name=f"tool.{name}",
                    kind="retrieval" if name == "search_support_knowledge_base" else "tool",
                    duration_ms=latency,
                    ended_at=int(time.time() * 1000),
                    status="ok" if ok else "error",
                    output_preview=_preview(json.dumps(payload or error, default=str)),
                    attributes={"arguments": args},
                ),
            )
            yield StepEvent(
                turn_id=state.turn_id,
                step_id=step_id,
                label=spec_label,
                status="completed" if ok else "failed",
                detail=_result_detail(name, ok, payload, error),
                kind="retrieval" if name == "search_support_knowledge_base" else "tool",
                duration_ms=latency,
            )

            # Retrieval emits its own evidence + guardrail events.
            if name == "search_support_knowledge_base":
                outcome = ctx.extras.get("last_retrieval")
                if outcome is not None:
                    state.last_retrieval = outcome
                    state.retrieval_ms += outcome.latency_ms
                    state.add_usage(outcome.usage)
                    yield RetrievalEvent(
                        turn_id=state.turn_id,
                        query=outcome.query,
                        chunks=outcome.chunks,
                        confidence=outcome.confidence,
                    )
                    passed = outcome.confidence.verdict != "out_of_scope"
                    yield GuardrailEvent(
                        turn_id=state.turn_id,
                        name="retrieval_confidence",
                        passed=passed,
                        confidence=outcome.confidence,
                        reason=(
                            f"top score {outcome.confidence.top_score} vs floor "
                            f"{outcome.confidence.floor}"
                        ),
                    )
                    if not passed:
                        state.out_of_scope_hits += 1

            # Feed the result back to the model.
            state.working_messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": name,
                    "content": json.dumps(
                        payload if ok else {"error": error}, default=str
                    )[:8000],
                }
            )

        if state.tool_failures >= MAX_TOOL_FAILURES:
            state.escalation_reason = "repeated_tool_failures"
            state.node = "escalate"
            return
        if state.out_of_scope_hits >= MAX_OUT_OF_SCOPE:
            state.escalation_reason = "no_grounded_support"
            state.node = "escalate"
            return
        state.node = "reason"

    # ------------------------------------------------------------------
    # node: verify
    # ------------------------------------------------------------------
    async def _node_verify(
        self, state: TurnState, ctx: ToolContext
    ) -> AsyncIterator[AgentEvent]:
        retrieval = state.last_retrieval
        chunks = retrieval.chunks if retrieval else []

        # The agent already decided to escalate by calling the ticket tool.
        if ctx.session.escalation_ticket_ids and any(
            r.name == "create_escalation_ticket" and r.ok for r in state.tool_results
        ):
            state.escalated = True
            state.escalation_ticket_id = ctx.session.escalation_ticket_ids[-1]
            state.final_text = state.draft
            state.node = "finalize"
            return

        if not self.settings.enable_grounding_verifier or not chunks:
            state.final_text = state.draft
            state.node = "finalize"
            return

        step_id = state.next_step_id()
        yield StepEvent(
            turn_id=state.turn_id,
            step_id=step_id,
            label="Verifying answer against policy",
            status="started",
            kind="guardrail",
        )
        started = time.perf_counter()
        score, reason, usage = await self.retriever.verify_grounding(
            draft=state.draft, chunks=chunks, tool_facts=state.tool_facts()
        )
        elapsed = int((time.perf_counter() - started) * 1000)
        state.llm_ms += elapsed
        state.add_usage(usage)
        passed = score >= self.settings.grounding_min_score

        confidence = (
            retrieval.confidence.model_copy(
                update={"grounding_score": score, "grounding_reason": reason}
            )
            if retrieval
            else None
        )
        yield GuardrailEvent(
            turn_id=state.turn_id,
            name="grounding_verifier",
            passed=passed,
            confidence=confidence,
            reason=reason,
        )
        yield TraceEvent(
            turn_id=state.turn_id,
            span=TraceSpan(
                name="guardrail.grounding",
                kind="guardrail",
                duration_ms=elapsed,
                ended_at=int(time.time() * 1000),
                status="ok" if passed else "error",
                model=self.settings.resolved_verifier_model,
                usage=usage,
                output_preview=f"score={score:.2f} :: {reason}",
            ),
        )
        yield StepEvent(
            turn_id=state.turn_id,
            step_id=step_id,
            label="Verifying answer against policy",
            status="completed" if passed else "failed",
            detail=f"grounding {score:.2f} (min {self.settings.grounding_min_score})",
            kind="guardrail",
            duration_ms=elapsed,
        )

        if passed:
            state.final_text = state.draft
            state.node = "finalize"
        else:
            state.escalation_reason = f"ungrounded_answer:{reason[:120]}"
            state.node = "escalate"

    # ------------------------------------------------------------------
    # node: escalate
    # ------------------------------------------------------------------
    async def _node_escalate(
        self, state: TurnState, ctx: ToolContext
    ) -> AsyncIterator[AgentEvent]:
        session = ctx.session
        reason = state.escalation_reason or "unresolved"
        step_id = state.next_step_id()
        yield StepEvent(
            turn_id=state.turn_id,
            step_id=step_id,
            label="Routing to a human specialist",
            status="started",
            kind="tool",
        )

        last_user = next(
            (m.content for m in reversed(session.messages) if m.role == "user"), ""
        )
        severity = _severity_for(reason, session.tier, last_user)
        attempted = (
            ", ".join(sorted({r.name for r in state.tool_results})) or "no tools ran"
        )
        summary = _escalation_summary(reason, last_user, state)

        started = time.perf_counter()
        try:
            data, latency = await self.registry.execute(
                "create_escalation_ticket",
                {
                    "reason": reason,
                    "summary": summary,
                    "customer_ask": last_user[:600],
                    "attempted": attempted,
                    "severity": severity,
                },
                ToolContext(
                    session=session,
                    settings=self.settings,
                    retriever=self.retriever,
                    simulate=None,  # never fault-inject the safety net
                ),
            )
            ticket_id = str(data.get("ticket_id"))
        except AgentError:
            latency = int((time.perf_counter() - started) * 1000)
            # Even the safety net failed. Say so honestly rather than inventing an id.
            state.escalated = True
            state.final_text = (
                "I wasn't able to answer this confidently, and our ticketing system "
                "is not responding either. Please email support@northwindcloud.example "
                "and mention this conversation — I'm sorry for the extra step."
            )
            yield StepEvent(
                turn_id=state.turn_id,
                step_id=step_id,
                label="Routing to a human specialist",
                status="failed",
                detail="ticketing system unavailable",
                kind="tool",
                duration_ms=latency,
            )
            state.node = "finalize"
            return

        state.tool_ms += latency
        state.escalated = True
        state.escalation_ticket_id = ticket_id
        state.final_text = _escalation_message(
            channel=state.channel,
            ticket_id=ticket_id,
            severity=severity,
            tier=session.tier,
            reason=reason,
            had_draft=bool(state.draft),
        )

        yield StepEvent(
            turn_id=state.turn_id,
            step_id=step_id,
            label="Routing to a human specialist",
            status="completed",
            detail=f"{ticket_id} · {severity}",
            kind="tool",
            duration_ms=latency,
        )
        yield EscalationEvent(
            turn_id=state.turn_id,
            ticket_id=ticket_id,
            reason=reason,
            summary=summary,
            priority=severity,
        )
        state.node = "finalize"

    # ------------------------------------------------------------------
    # node: finalize
    # ------------------------------------------------------------------
    async def _node_finalize(
        self, session: Session, state: TurnState
    ) -> AsyncIterator[AgentEvent]:
        text = state.final_text or state.draft or (
            "I'm not able to complete that right now. Would you like me to pass this "
            "to a human specialist?"
        )
        message = session.append(
            Message(role="assistant", content=text, channel=state.channel)
        )
        metrics = state.metrics()
        session.add_turn(metrics)
        yield MetricsEvent(turn_id=state.turn_id, metrics=metrics)
        yield DoneEvent(
            turn_id=state.turn_id,
            message=message,
            metrics=metrics,
            escalated=state.escalated,
        )
        state.node = "done"

    # ------------------------------------------------------------------
    # fatal path
    # ------------------------------------------------------------------
    async def _handle_fatal(
        self, session: Session, state: TurnState, exc: AgentError
    ) -> AsyncIterator[AgentEvent]:
        yield ErrorEvent(
            turn_id=state.turn_id,
            code=exc.code,
            message=exc.user_message,
            retryable=exc.retryable,
            fatal=True,
            detail=exc.message,
        )
        state.final_text = (
            f"{exc.user_message} Nothing was changed on your account. "
            "You can send that again, or ask me to get a human involved."
        )
        async for event in self._node_finalize(session, state):
            yield event

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _history_messages(session: Session, channel: Channel) -> list[dict[str, Any]]:
        """Flatten session memory into provider messages.

        Voice turns are tagged so the model knows the customer switched channels
        mid-conversation — the memory itself is shared.
        """
        out: list[dict[str, Any]] = []
        for msg in session.messages:
            if msg.role not in ("user", "assistant"):
                continue
            content = msg.content
            if msg.channel != channel:
                content = f"[{msg.channel}] {content}"
            out.append({"role": msg.role, "content": content})
        return out


# ----------------------------------------------------------------------
# module-level formatting helpers
# ----------------------------------------------------------------------


def _preview(text: str | None) -> str | None:
    if not text:
        return None
    text = text.strip()
    return text if len(text) <= PREVIEW_CHARS else text[:PREVIEW_CHARS] + "…"


def _args_detail(name: str, args: dict[str, Any]) -> str | None:
    if name == "search_support_knowledge_base":
        return f"“{args.get('query', '')}”"
    if name == "verify_customer_identity":
        return str(args.get("identifier", ""))[:80]
    if name == "issue_refund":
        return f"${args.get('amount_usd')} · {args.get('charge_id') or 'no charge id'}"
    if name == "update_account_field":
        return f"{args.get('field')} → {args.get('value')}"
    if name == "create_escalation_ticket":
        return str(args.get("reason", ""))[:80]
    return None


def _result_detail(
    name: str, ok: bool, payload: dict[str, Any] | None, error: dict[str, Any] | None
) -> str | None:
    if not ok:
        return (error or {}).get("message") or "failed"
    payload = payload or {}
    if name == "verify_customer_identity":
        if payload.get("verified"):
            return f"{payload.get('name')} · {payload.get('tier')} · {payload.get('contract_status')}"
        return "no match"
    if name == "get_account_entitlements":
        ent = payload.get("entitlements", {})
        return (
            f"{payload.get('tier')} · limit ${ent.get('refund_auto_approve_limit_usd')} "
            f"· {ent.get('auto_refunds_remaining_12mo')} left"
        )
    if name == "search_support_knowledge_base":
        conf = payload.get("confidence", {})
        return (
            f"{len(payload.get('passages', []))} passages · top "
            f"{conf.get('top_score')} · {conf.get('verdict')}"
        )
    if name == "issue_refund":
        if payload.get("approved"):
            return f"approved {payload.get('refund_id')} · ${payload.get('amount_usd')}"
        return f"denied · {payload.get('denial_code')}"
    if name == "update_account_field":
        return "updated" if payload.get("updated") else f"blocked · {payload.get('reason')}"
    if name == "create_escalation_ticket":
        return f"{payload.get('ticket_id')} · {payload.get('severity')}"
    return None


_SEV1_SIGNALS = ("breach", "unauthorised", "unauthorized", "leaked", "hacked", "down", "outage")


def _severity_for(reason: str, tier: str | None, user_text: str) -> str:
    text = user_text.lower()
    if any(signal in text for signal in _SEV1_SIGNALS):
        return "sev1"
    if reason.startswith("model_failure") or reason == "repeated_tool_failures":
        return "sev2"
    if (tier or "").lower() == "enterprise":
        return "sev2"
    return "sev3"


_REASON_COPY = {
    "no_grounded_support": "I couldn't find anything in our policy library that covers this.",
    "repeated_tool_failures": "One of our internal systems is failing to respond.",
    "step_budget_exhausted": "This needs more digging than I can do on my own.",
    "model_returned_nothing": "I hit a problem working this out.",
}


def _escalation_summary(reason: str, user_text: str, state: TurnState) -> str:
    tools = ", ".join(f"{r.name}({'ok' if r.ok else 'failed'})" for r in state.tool_results)
    return (
        f"Automated agent could not resolve the request. Trigger: {reason}. "
        f"Customer asked: {user_text[:300]}. Tools run: {tools or 'none'}. "
        f"Draft answer withheld: {'yes' if state.draft else 'no'}."
    )


def _escalation_message(
    *,
    channel: Channel,
    ticket_id: str,
    severity: str,
    tier: str | None,
    reason: str,
    had_draft: bool,
) -> str:
    reason_line = next(
        (copy for key, copy in _REASON_COPY.items() if reason.startswith(key)),
        "I don't have enough grounded information to answer this safely.",
    )
    if reason.startswith("ungrounded_answer"):
        reason_line = (
            "I had a draft answer but it wasn't fully supported by our documented "
            "policy, so I'm not going to give you something I can't stand behind."
        )
    if reason.startswith("model_failure"):
        reason_line = "I hit a technical problem part-way through."

    target = response_target(tier, severity)
    if channel == "voice":
        return ESCALATION_TEMPLATE_VOICE.format(
            ticket_spoken=spoken_ticket(ticket_id),
            reason_line=reason_line,
            response_line=target,
        )
    extra = (
        "Nothing on your account was changed."
        if not had_draft
        else "I've attached what I found so far to the ticket so you don't repeat yourself."
    )
    return ESCALATION_TEMPLATE_CHAT.format(
        ticket_id=ticket_id,
        severity_label=severity.upper().replace("SEV", "Sev-"),
        reason_line=reason_line,
        response_line=target,
        extra=extra,
    )


__all__ = ["Orchestrator", "Usage", "ConfidenceReport"]
