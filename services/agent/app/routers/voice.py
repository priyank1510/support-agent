"""Live voice mode.

Architecture
------------
The browser talks WebRTC directly to the OpenAI Realtime API — that is what keeps
mouth-to-ear latency low and gives us native barge-in (server VAD cancels the
model's audio the moment the customer starts speaking). Routing audio through our
own backend would add a hop and buy nothing.

What the backend still owns:
  * **Credentials.** The browser never sees the API key; it gets a short-lived
    ephemeral client secret minted here.
  * **The agent's behaviour.** The system prompt and the tool schemas are the same
    objects the chat orchestrator uses, so voice and text are one agent.
  * **Tool execution.** The realtime model emits function calls; the client posts
    them to `/api/voice/tool`, which runs them through the *same* registry, against
    the *same* session, with the same policy enforcement. A refund issued by voice
    is identical to one issued by chat.
  * **Memory.** Transcripts are posted back to the session so switching channels
    mid-conversation keeps full context.
"""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Request

from ..agent.prompts import build_system_prompt
from ..errors import AgentError
from ..schemas import (
    Message,
    ToolExecuteRequest,
    ToolResult,
    TraceSpan,
    TranscriptAppend,
    VoiceSessionRequest,
    VoiceSessionResponse,
)
from ..tools.base import ToolContext

router = APIRouter(prefix="/api/voice", tags=["voice"])


@router.post("/session", response_model=VoiceSessionResponse)
async def create_voice_session(request: Request, body: VoiceSessionRequest):  # type: ignore[no-untyped-def]
    runtime = request.app.state.runtime
    session = runtime.sessions.get_or_create(body.session_id)
    settings = runtime.settings

    instructions = build_system_prompt(session, channel="voice")
    tools = runtime.registry.realtime_schemas()

    payload: dict[str, Any] = {
        "model": settings.realtime_model,
        "voice": settings.realtime_voice,
        "instructions": instructions,
        "modalities": ["audio", "text"],
        "input_audio_transcription": {"model": "whisper-1"},
        "turn_detection": {
            "type": "server_vad",
            "threshold": 0.55,
            "prefix_padding_ms": 250,
            "silence_duration_ms": 550,
            # Let the model start replying as soon as the customer stops, and
            # cancel its own audio when they start again (barge-in).
            "create_response": True,
            "interrupt_response": True,
        },
        "tools": tools,
        "tool_choice": "auto",
        "temperature": 0.7,
    }

    data = await runtime.llm.create_realtime_session(payload)
    secret = (data.get("client_secret") or {}).get("value", "")
    expires = int((data.get("client_secret") or {}).get("expires_at", 0)) or int(
        time.time() + 60
    )
    return VoiceSessionResponse(
        session_id=session.id,
        client_secret=secret,
        expires_at=expires,
        model=settings.realtime_model,
        voice=settings.realtime_voice,
        instructions=instructions,
        tools=tools,
    )


@router.post("/tool")
async def execute_voice_tool(request: Request, body: ToolExecuteRequest):  # type: ignore[no-untyped-def]
    """Run one realtime function call through the shared tool registry."""
    runtime = request.app.state.runtime
    session = runtime.sessions.get_or_create(body.session_id)
    ctx = ToolContext(
        session=session, settings=runtime.settings, retriever=runtime.retriever
    )
    session.last_channel = "voice"

    started = time.perf_counter()
    try:
        data, latency = await runtime.registry.execute(body.name, body.arguments, ctx)
        result = ToolResult(
            tool_call_id=body.call_id,
            name=body.name,
            ok=True,
            data=data,
            latency_ms=latency,
        )
    except AgentError as exc:
        latency = int((time.perf_counter() - started) * 1000)
        result = ToolResult(
            tool_call_id=body.call_id,
            name=body.name,
            ok=False,
            error=exc.to_payload(),
            latency_ms=latency,
        )

    session.add_span(
        TraceSpan(
            name=f"voice.tool.{body.name}",
            kind="tool",
            duration_ms=latency,
            ended_at=int(time.time() * 1000),
            status="ok" if result.ok else "error",
            attributes={"arguments": body.arguments, "channel": "voice"},
        )
    )

    retrieval = ctx.extras.get("last_retrieval")
    return {
        "result": result.model_dump(),
        "confidence": retrieval.confidence.model_dump() if retrieval else None,
        "chunks": [c.model_dump() for c in retrieval.chunks] if retrieval else [],
        "session": {
            "identity_verified": session.identity_verified,
            "customer_name": session.customer_name,
            "tier": session.tier,
            "contract_status": session.contract_status,
            "escalation_ticket_ids": session.escalation_ticket_ids,
        },
    }


@router.post("/transcript")
async def append_transcript(
    request: Request, session_id: str, body: TranscriptAppend
):  # type: ignore[no-untyped-def]
    """Persist a voice turn into the shared session memory."""
    runtime = request.app.state.runtime
    session = runtime.sessions.get_or_create(session_id)
    message = session.append(
        Message(role=body.role, content=body.content, channel=body.channel)
    )
    return {"ok": True, "message": message.model_dump()}
