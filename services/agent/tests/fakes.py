"""A scripted LLM used to drive the orchestrator deterministically in tests."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from app.errors import AgentError
from app.llm.client import ChatChunk, ChatResult
from app.schemas import Usage


@dataclass
class ScriptedTurn:
    content: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    raises: AgentError | None = None


def tool_call(name: str, call_id: str, **arguments: Any) -> dict[str, Any]:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


class FakeLLM:
    """Implements the subset of `LLMClient` the orchestrator depends on."""

    def __init__(self, script: list[ScriptedTurn]) -> None:
        self.script = list(script)
        self.calls: list[list[dict[str, Any]]] = []

    async def startup(self) -> None:  # pragma: no cover - parity with the real client
        return None

    async def shutdown(self) -> None:  # pragma: no cover
        return None

    async def stream(self, *, messages, **_: Any) -> AsyncIterator[ChatChunk | ChatResult]:
        self.calls.append(messages)
        turn = self.script.pop(0) if self.script else ScriptedTurn(content="(no script)")
        if turn.raises is not None:
            raise turn.raises

        for piece in _tokenise(turn.content):
            yield ChatChunk(content_delta=piece)

        yield ChatResult(
            content=turn.content,
            tool_calls=turn.tool_calls,
            finish_reason="tool_calls" if turn.tool_calls else "stop",
            usage=Usage(
                prompt_tokens=120,
                completion_tokens=max(1, len(turn.content) // 4),
                total_tokens=120 + max(1, len(turn.content) // 4),
                cost_usd=0.000123,
            ),
            model="fake-model",
        )

    async def complete(self, **_: Any) -> ChatResult:  # pragma: no cover - verifier off
        return ChatResult(content="{}", model="fake-model")


def _tokenise(text: str) -> list[str]:
    if not text:
        return []
    return [text[i : i + 12] for i in range(0, len(text), 12)]
