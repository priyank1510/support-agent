"""Tool contract and registry.

Every tool is a small, independently testable unit with:
 * a JSON-schema parameter spec (sent verbatim to both the chat model and the
   realtime voice model, so text and voice share one capability surface),
 * a pure-ish `run` that receives a typed `ToolContext`,
 * an explicit `writes` flag used for UI labelling and audit.

Business rules (refund ceilings, tier gating, escalation triggers) live *inside*
tools as deterministic code. The model chooses which tool to call; it never gets
to decide whether a $900 refund is allowed.
"""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Protocol

from ..config import Settings
from ..errors import ToolFailed, ToolNotFound, ToolTimeout

if TYPE_CHECKING:  # pragma: no cover
    from ..rag.retriever import Retriever
    from ..session.store import Session

TOOL_TIMEOUT_SECONDS = 12.0


@dataclass
class ToolContext:
    session: "Session"
    settings: Settings
    retriever: "Retriever"
    simulate: str | None = None
    extras: dict[str, Any] = field(default_factory=dict)


class Tool(Protocol):
    name: str
    description: str
    parameters: dict[str, Any]
    writes: bool
    label: str

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]: ...


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[dict[str, Any], ToolContext], Awaitable[dict[str, Any]]]
    label: str
    writes: bool = False
    requires_identity: bool = True

    def openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    def realtime_schema(self) -> dict[str, Any]:
        """The realtime API takes a flattened function definition."""
        return {
            "type": "function",
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        }


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> ToolSpec:
        self._tools[spec.name] = spec
        return spec

    def get(self, name: str) -> ToolSpec:
        if name not in self._tools:
            raise ToolNotFound(f"no tool named {name!r}")
        return self._tools[name]

    def all(self) -> list[ToolSpec]:
        return list(self._tools.values())

    def openai_schemas(self) -> list[dict[str, Any]]:
        return [t.openai_schema() for t in self._tools.values()]

    def realtime_schemas(self) -> list[dict[str, Any]]:
        return [t.realtime_schema() for t in self._tools.values()]

    async def execute(
        self, name: str, args: dict[str, Any], ctx: ToolContext
    ) -> tuple[dict[str, Any], int]:
        """Run a tool with a hard timeout and deterministic fault injection."""
        spec = self.get(name)
        started = time.perf_counter()

        _maybe_inject_failure(name, ctx)

        if spec.requires_identity and not ctx.session.identity_verified:
            raise ToolFailed(
                f"{name} requires a verified customer",
                user_message=(
                    "I need to verify the account before I can do that. "
                    "What email address is on the account?"
                ),
                details={"needs": "identity_verification"},
            )
        try:
            data = await asyncio.wait_for(
                spec.handler(args, ctx), timeout=TOOL_TIMEOUT_SECONDS
            )
        except asyncio.TimeoutError as exc:
            raise ToolTimeout(f"{name} exceeded {TOOL_TIMEOUT_SECONDS}s") from exc
        except ToolFailed:
            raise
        except Exception as exc:  # noqa: BLE001 - normalise tool crashes
            raise ToolFailed(f"{name} raised {type(exc).__name__}: {exc}") from exc
        return data, int((time.perf_counter() - started) * 1000)


def _maybe_inject_failure(name: str, ctx: ToolContext) -> None:
    """Fault injection for the resilience demo.

    Triggered either by an explicit `simulate` switch from the UI or by the
    `SIMULATE_TOOL_FAILURE_RATE` env var (chaos mode).
    """
    if ctx.simulate == "tool_failure" and name in {
        "get_account_entitlements",
        "issue_refund",
        "search_support_knowledge_base",
    }:
        ctx.simulate = None  # fail once, then let the retry succeed
        raise ToolFailed(
            f"simulated upstream failure in {name}",
            user_message="An internal system call failed.",
            details={"simulated": True, "tool": name},
        )
    rate = ctx.settings.simulate_tool_failure_rate
    if rate > 0 and random.random() < rate:
        raise ToolFailed(
            f"chaos failure in {name}",
            user_message="An internal system call failed.",
            details={"simulated": True, "tool": name, "mode": "chaos"},
        )
