"""Cross-cutting HTTP concerns: request ids, timing and rate limiting."""

from __future__ import annotations

import time
import uuid
from collections import deque
from typing import Deque

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from .config import Settings


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        started = time.perf_counter()
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["x-request-id"] = request_id
        response.headers["x-response-time-ms"] = str(
            int((time.perf_counter() - started) * 1000)
        )
        return response


class SlidingWindowRateLimiter:
    """Per-client sliding window, plus a short burst window.

    In-process on purpose: a single Render/Fly instance is the deployment target
    and a Redis dependency would buy nothing here. The limiter is behind one
    class so swapping in a shared backend is a contained change.
    """

    def __init__(self, per_minute: int, burst: int) -> None:
        self.per_minute = per_minute
        self.burst = burst
        self._hits: dict[str, Deque[float]] = {}

    def check(self, key: str) -> tuple[bool, float]:
        now = time.time()
        window = self._hits.setdefault(key, deque())
        while window and now - window[0] > 60.0:
            window.popleft()

        if len(window) >= self.per_minute:
            return False, round(60.0 - (now - window[0]), 2)

        recent = sum(1 for t in window if now - t < 5.0)
        if recent >= self.burst:
            return False, 5.0

        window.append(now)
        if len(self._hits) > 5000:  # cheap unbounded-growth guard
            for stale_key in [k for k, v in self._hits.items() if not v][:1000]:
                self._hits.pop(stale_key, None)
        return True, 0.0


class RateLimitMiddleware(BaseHTTPMiddleware):
    EXEMPT_PREFIXES = ("/health", "/docs", "/openapi.json", "/redoc")

    def __init__(self, app, settings: Settings) -> None:  # type: ignore[no-untyped-def]
        super().__init__(app)
        self.limiter = SlidingWindowRateLimiter(
            settings.rate_limit_per_minute, settings.rate_limit_burst
        )

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        if request.method == "OPTIONS" or request.url.path.startswith(
            self.EXEMPT_PREFIXES
        ):
            return await call_next(request)

        client = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        key = client or (request.client.host if request.client else "anonymous")
        allowed, retry_after = self.limiter.check(key)
        if not allowed:
            return JSONResponse(
                status_code=429,
                headers={"retry-after": str(int(retry_after) or 1)},
                content={
                    "code": "rate_limited",
                    "message": "You are sending requests too quickly. Give it a moment.",
                    "retryable": True,
                    "retry_after": retry_after,
                },
            )
        return await call_next(request)
