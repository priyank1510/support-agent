"""Streaming chat endpoint."""

from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from pydantic import BaseModel

from ..schemas import ChatRequest, ErrorEvent, SessionEvent
from ..session.store import Session
from .sse import sse_response

router = APIRouter(prefix="/api/chat", tags=["chat"])

ALLOWED_SIMULATIONS = {"tool_failure", "llm_timeout", "llm_rate_limit"}


@router.post("/stream")
async def stream_chat(request: Request, body: ChatRequest):  # type: ignore[no-untyped-def]
    runtime = request.app.state.runtime
    session: Session = runtime.sessions.get_or_create(body.session_id)
    simulate = body.simulate if body.simulate in ALLOWED_SIMULATIONS else None

    async def events() -> AsyncIterator[BaseModel]:
        lock = runtime.sessions.lock(session.id)
        # One turn at a time per session: voice and chat share the same memory.
        async with lock:
            turn_started = False
            try:
                async for event in runtime.orchestrator.run_turn(
                    session=session,
                    user_text=body.message,
                    channel="chat",
                    simulate=simulate,
                ):
                    if not turn_started:
                        turn_started = True
                        yield SessionEvent(
                            turn_id=event.turn_id,
                            session_id=session.id,
                            channel="chat",
                        )
                    runtime_spans = getattr(event, "span", None)
                    if runtime_spans is not None:
                        session.add_span(runtime_spans)
                    yield event
            except Exception as exc:  # noqa: BLE001 - last line of defence
                yield ErrorEvent(
                    turn_id="turn_unknown",
                    code="internal",
                    message="The conversation stream failed unexpectedly.",
                    detail=f"{type(exc).__name__}: {exc}",
                    fatal=True,
                )

    return sse_response(events())
