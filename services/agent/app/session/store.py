"""Session state shared by the chat and voice channels.

One `Session` holds the whole conversation regardless of how each turn arrived.
A customer can start by typing, switch to voice mid-way, and the agent still
knows who they are and what has already been done — identity, tier, tool actions
taken and the full message history are channel-agnostic.

Storage is an in-process TTL map. For multi-instance deployments swap
`SessionStore` for a Redis-backed implementation; the interface is deliberately
small (get / create / touch / append).
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

from ..errors import SessionNotFound
from ..schemas import Channel, Message, TraceSpan, TurnMetrics, Usage, new_id

MAX_HISTORY_MESSAGES = 40


@dataclass
class Session:
    id: str
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    # identity
    identity_verified: bool = False
    customer_id: str | None = None
    customer_name: str | None = None
    company: str | None = None
    tier: str | None = None
    contract_status: str | None = None

    # conversation
    messages: list[Message] = field(default_factory=list)
    last_channel: Channel = "chat"

    # audit / telemetry
    actions: list[dict[str, Any]] = field(default_factory=list)
    escalation_ticket_ids: list[str] = field(default_factory=list)
    spans: list[TraceSpan] = field(default_factory=list)
    turns: list[TurnMetrics] = field(default_factory=list)
    total_usage: Usage = field(default_factory=Usage)
    unresolved_repeats: dict[str, int] = field(default_factory=dict)

    # -- mutation ---------------------------------------------------------
    def touch(self) -> None:
        self.updated_at = time.time()

    def set_identity(
        self,
        *,
        customer_id: str,
        name: str,
        tier: str,
        contract_status: str,
        company: str = "",
    ) -> None:
        self.identity_verified = True
        self.customer_id = customer_id
        self.customer_name = name
        self.tier = tier
        self.contract_status = contract_status
        self.company = company
        self.touch()

    def append(self, message: Message) -> Message:
        self.messages.append(message)
        if len(self.messages) > MAX_HISTORY_MESSAGES:
            # Keep the newest window; identity and actions carry the older context.
            self.messages = self.messages[-MAX_HISTORY_MESSAGES:]
        self.last_channel = message.channel
        self.touch()
        return message

    def record_action(self, kind: str, payload: dict[str, Any]) -> None:
        self.actions.append({"kind": kind, "at": int(time.time() * 1000), **payload})
        self.touch()

    def mark_escalated(self, ticket_id: str) -> None:
        self.escalation_ticket_ids.append(ticket_id)
        self.touch()

    def add_span(self, span: TraceSpan) -> None:
        self.spans.append(span)
        if len(self.spans) > 200:
            self.spans = self.spans[-200:]

    def add_turn(self, metrics: TurnMetrics) -> None:
        self.turns.append(metrics)
        self.total_usage = self.total_usage.merge(metrics.usage)
        if len(self.turns) > 50:
            self.turns = self.turns[-50:]

    # -- views ------------------------------------------------------------
    def identity_summary(self) -> str:
        if not self.identity_verified:
            return "Customer identity is NOT yet verified."
        return (
            f"Verified customer: {self.customer_name} ({self.customer_id}) at "
            f"{self.company or 'unknown company'}. Tier: {self.tier}. "
            f"Contract status: {self.contract_status}."
        )

    def action_summary(self) -> str:
        if not self.actions:
            return "No account actions have been taken in this conversation yet."
        lines = []
        for action in self.actions[-6:]:
            if action["kind"] == "refund":
                lines.append(
                    f"- Refund {action.get('refund_id')} of "
                    f"${action.get('amount_usd')} already issued."
                )
            elif action["kind"] == "update_field":
                lines.append(
                    f"- Field `{action.get('field')}` already updated to "
                    f"{action.get('value')!r}."
                )
        if self.escalation_ticket_ids:
            lines.append(
                f"- Escalation tickets opened: {', '.join(self.escalation_ticket_ids)}."
            )
        return "\n".join(lines) or "No account actions taken yet."

    def to_public(self) -> dict[str, Any]:
        return {
            "session_id": self.id,
            "identity_verified": self.identity_verified,
            "customer_id": self.customer_id,
            "customer_name": self.customer_name,
            "company": self.company,
            "tier": self.tier,
            "contract_status": self.contract_status,
            "message_count": len(self.messages),
            "escalation_ticket_ids": self.escalation_ticket_ids,
            "total_usage": self.total_usage.model_dump(),
            "turns": [t.model_dump() for t in self.turns[-20:]],
            "spans": [s.model_dump() for s in self.spans[-60:]],
            "actions": self.actions[-20:],
        }


class SessionStore:
    def __init__(self, ttl_seconds: int, max_sessions: int) -> None:
        self.ttl = ttl_seconds
        self.max_sessions = max_sessions
        self._sessions: dict[str, Session] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def _evict(self) -> None:
        now = time.time()
        stale = [k for k, s in self._sessions.items() if now - s.updated_at > self.ttl]
        for key in stale:
            self._sessions.pop(key, None)
            self._locks.pop(key, None)
        if len(self._sessions) > self.max_sessions:
            ordered = sorted(self._sessions.items(), key=lambda kv: kv[1].updated_at)
            for key, _ in ordered[: len(self._sessions) - self.max_sessions]:
                self._sessions.pop(key, None)
                self._locks.pop(key, None)

    def create(self) -> Session:
        session = Session(id=new_id("sess"))
        self._sessions[session.id] = session
        self._locks[session.id] = asyncio.Lock()
        # Evict *after* inserting, so the cap is an actual ceiling on the map.
        self._evict()
        return session

    def get(self, session_id: str) -> Session:
        self._evict()
        session = self._sessions.get(session_id)
        if session is None:
            raise SessionNotFound(f"session {session_id} expired or never existed")
        session.touch()
        return session

    def get_or_create(self, session_id: str | None) -> Session:
        if not session_id:
            return self.create()
        try:
            return self.get(session_id)
        except SessionNotFound:
            # A stale client id should start a fresh conversation, not 404 the UI.
            self._evict()
            session = Session(id=session_id)
            self._sessions[session_id] = session
            self._locks[session_id] = asyncio.Lock()
            return session

    def lock(self, session_id: str) -> asyncio.Lock:
        return self._locks.setdefault(session_id, asyncio.Lock())

    def count(self) -> int:
        return len(self._sessions)
