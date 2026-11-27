"""Wire contracts shared with the web client.

`apps/web/lib/types.ts` mirrors these definitions; keep the two in sync.
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field

Role = Literal["user", "assistant", "system", "tool"]
Channel = Literal["chat", "voice"]
StepStatus = Literal["started", "completed", "failed", "skipped"]


def _now_ms() -> int:
    return int(time.time() * 1000)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


# --------------------------------------------------------------------------
# Conversation
# --------------------------------------------------------------------------


class Message(BaseModel):
    id: str = Field(default_factory=lambda: new_id("msg"))
    role: Role
    content: str
    channel: Channel = "chat"
    created_at: int = Field(default_factory=_now_ms)
    tool_call_id: str | None = None
    name: str | None = None


class ChatRequest(BaseModel):
    session_id: str | None = None
    message: str = Field(min_length=1, max_length=4000)
    customer_hint: str | None = Field(
        default=None,
        description="Email or customer id the UI already knows (demo convenience).",
    )
    simulate: str | None = Field(
        default=None,
        description="Fault-injection switch for demos: tool_failure | llm_timeout | llm_rate_limit",
    )


class TranscriptAppend(BaseModel):
    role: Role
    content: str
    channel: Channel = "voice"


# --------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any]


class ToolResult(BaseModel):
    tool_call_id: str
    name: str
    ok: bool
    data: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    latency_ms: int = 0


class ToolExecuteRequest(BaseModel):
    """Used by the voice client to run a function call against the same registry."""

    session_id: str
    call_id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


# --------------------------------------------------------------------------
# Retrieval
# --------------------------------------------------------------------------


class RetrievedChunk(BaseModel):
    id: str
    doc_id: str
    title: str
    section: str | None = None
    text: str
    score: float
    tier_scope: list[str] = Field(default_factory=list)
    source: str | None = None


class ConfidenceReport(BaseModel):
    top_score: float
    mean_score: float
    supporting_chunks: int
    floor: float
    answer_threshold: float
    verdict: Literal["grounded", "weak", "out_of_scope"]
    grounding_score: float | None = None
    grounding_reason: str | None = None


# --------------------------------------------------------------------------
# Telemetry
# --------------------------------------------------------------------------


class Usage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0

    def merge(self, other: "Usage") -> "Usage":
        return Usage(
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            completion_tokens=self.completion_tokens + other.completion_tokens,
            total_tokens=self.total_tokens + other.total_tokens,
            cost_usd=round(self.cost_usd + other.cost_usd, 6),
        )


class TraceSpan(BaseModel):
    id: str = Field(default_factory=lambda: new_id("span"))
    name: str
    kind: Literal["llm", "tool", "retrieval", "guardrail", "node"]
    started_at: int = Field(default_factory=_now_ms)
    ended_at: int | None = None
    duration_ms: int | None = None
    status: Literal["ok", "error"] = "ok"
    model: str | None = None
    usage: Usage | None = None
    prompt_preview: str | None = None
    output_preview: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class TurnMetrics(BaseModel):
    turn_id: str
    channel: Channel
    started_at: int
    ended_at: int | None = None
    total_ms: int | None = None
    time_to_first_token_ms: int | None = None
    llm_ms: int = 0
    tool_ms: int = 0
    retrieval_ms: int = 0
    tool_calls: int = 0
    usage: Usage = Field(default_factory=Usage)


# --------------------------------------------------------------------------
# Stream events (SSE `event:` names match the literal in `type`)
# --------------------------------------------------------------------------


class BaseEvent(BaseModel):
    type: str
    turn_id: str
    at: int = Field(default_factory=_now_ms)


class SessionEvent(BaseEvent):
    type: Literal["session"] = "session"
    session_id: str
    channel: Channel


class StepEvent(BaseEvent):
    """Human-readable progress for the status rail in the UI."""

    type: Literal["step"] = "step"
    step_id: str
    label: str
    status: StepStatus
    detail: str | None = None
    kind: Literal["llm", "tool", "retrieval", "guardrail", "node"] = "node"
    duration_ms: int | None = None


class TokenEvent(BaseEvent):
    type: Literal["token"] = "token"
    delta: str


class ToolCallEvent(BaseEvent):
    type: Literal["tool_call"] = "tool_call"
    call: ToolCall


class ToolResultEvent(BaseEvent):
    type: Literal["tool_result"] = "tool_result"
    result: ToolResult


class RetrievalEvent(BaseEvent):
    type: Literal["retrieval"] = "retrieval"
    query: str
    chunks: list[RetrievedChunk]
    confidence: ConfidenceReport


class GuardrailEvent(BaseEvent):
    type: Literal["guardrail"] = "guardrail"
    name: str
    passed: bool
    confidence: ConfidenceReport | None = None
    reason: str | None = None


class EscalationEvent(BaseEvent):
    type: Literal["escalation"] = "escalation"
    ticket_id: str
    reason: str
    summary: str
    priority: str


class TraceEvent(BaseEvent):
    type: Literal["trace"] = "trace"
    span: TraceSpan


class MetricsEvent(BaseEvent):
    type: Literal["metrics"] = "metrics"
    metrics: TurnMetrics


class ErrorEvent(BaseEvent):
    type: Literal["error"] = "error"
    code: str
    message: str
    retryable: bool = False
    fatal: bool = False
    detail: str | None = None


class DoneEvent(BaseEvent):
    type: Literal["done"] = "done"
    message: Message
    metrics: TurnMetrics
    escalated: bool = False


AgentEvent = (
    SessionEvent
    | StepEvent
    | TokenEvent
    | ToolCallEvent
    | ToolResultEvent
    | RetrievalEvent
    | GuardrailEvent
    | EscalationEvent
    | TraceEvent
    | MetricsEvent
    | ErrorEvent
    | DoneEvent
)


# --------------------------------------------------------------------------
# Voice
# --------------------------------------------------------------------------


class VoiceSessionRequest(BaseModel):
    session_id: str | None = None


class VoiceSessionResponse(BaseModel):
    session_id: str
    client_secret: str
    expires_at: int
    model: str
    voice: str
    instructions: str
    tools: list[dict[str, Any]]
