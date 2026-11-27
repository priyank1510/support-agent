"""Per-turn state for the orchestrator state machine."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Literal

from ..rag.retriever import RetrievalOutcome
from ..schemas import Channel, ToolResult, TurnMetrics, Usage, new_id

Node = Literal["reason", "act", "verify", "escalate", "finalize", "done"]


@dataclass
class TurnState:
    channel: Channel
    turn_id: str = field(default_factory=lambda: new_id("turn"))
    node: Node = "reason"
    step_index: int = 0
    iterations: int = 0

    working_messages: list[dict[str, Any]] = field(default_factory=list)
    draft: str = ""
    final_text: str = ""

    tool_results: list[ToolResult] = field(default_factory=list)
    tool_failures: int = 0
    tool_calls_made: int = 0
    out_of_scope_hits: int = 0
    last_retrieval: RetrievalOutcome | None = None

    escalated: bool = False
    escalation_ticket_id: str | None = None
    escalation_reason: str | None = None

    started_at: float = field(default_factory=time.perf_counter)
    started_at_ms: int = field(default_factory=lambda: int(time.time() * 1000))
    first_token_at: float | None = None
    llm_ms: int = 0
    tool_ms: int = 0
    retrieval_ms: int = 0
    usage: Usage = field(default_factory=Usage)

    def next_step_id(self) -> str:
        self.step_index += 1
        return f"{self.turn_id}:{self.step_index:02d}"

    def add_usage(self, usage: Usage) -> None:
        self.usage = self.usage.merge(usage)

    def tool_facts(self) -> str:
        """Compact digest of this turn's tool output, fed to the grounding verifier."""
        lines: list[str] = []
        for result in self.tool_results:
            if result.ok and result.name != "search_support_knowledge_base":
                lines.append(f"{result.name}: {result.data}")
        return "\n".join(lines)[:4000]

    def metrics(self) -> TurnMetrics:
        now = time.perf_counter()
        ttft = (
            int((self.first_token_at - self.started_at) * 1000)
            if self.first_token_at
            else None
        )
        return TurnMetrics(
            turn_id=self.turn_id,
            channel=self.channel,
            started_at=self.started_at_ms,
            ended_at=int(time.time() * 1000),
            total_ms=int((now - self.started_at) * 1000),
            time_to_first_token_ms=ttft,
            llm_ms=self.llm_ms,
            tool_ms=self.tool_ms,
            retrieval_ms=self.retrieval_ms,
            tool_calls=self.tool_calls_made,
            usage=self.usage,
        )
