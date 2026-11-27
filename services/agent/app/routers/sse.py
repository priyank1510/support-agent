"""Server-sent-events plumbing.

The chat endpoint is a POST (the body carries session + message), so the browser
cannot use `EventSource`; the client reads the response body as a stream and
parses the same wire format. Keeping the format standard SSE means curl works
for debugging and a future GET endpoint needs no client change.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

from fastapi.responses import StreamingResponse
from pydantic import BaseModel

HEARTBEAT_SECONDS = 15.0

SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",  # disable nginx/proxy buffering
}


def format_event(event: BaseModel | dict) -> str:
    payload = event.model_dump() if isinstance(event, BaseModel) else event
    name = payload.get("type", "message")
    data = json.dumps(payload, default=str, separators=(",", ":"))
    return f"event: {name}\ndata: {data}\n\n"


async def with_heartbeat(
    source: AsyncIterator[BaseModel], interval: float = HEARTBEAT_SECONDS
) -> AsyncIterator[str]:
    """Interleave `: ping` comments so idle proxies don't drop the connection."""
    queue: asyncio.Queue[BaseModel | None] = asyncio.Queue()

    async def pump() -> None:
        try:
            async for item in source:
                await queue.put(item)
        finally:
            await queue.put(None)

    task = asyncio.create_task(pump())
    try:
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=interval)
            except asyncio.TimeoutError:
                yield ": ping\n\n"
                continue
            if item is None:
                return
            yield format_event(item)
    finally:
        task.cancel()


def sse_response(source: AsyncIterator[BaseModel]) -> StreamingResponse:
    return StreamingResponse(
        with_heartbeat(source),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )
