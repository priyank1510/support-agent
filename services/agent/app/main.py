"""FastAPI application entry point."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import get_settings
from .errors import AgentError
from .middleware import RateLimitMiddleware, RequestContextMiddleware
from .routers import admin, chat, session, voice
from .runtime import build_runtime

logger = logging.getLogger("support-agent")


@asynccontextmanager
async def lifespan(app: FastAPI):  # type: ignore[no-untyped-def]
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    runtime = build_runtime(settings)
    await runtime.llm.startup()
    app.state.runtime = runtime

    try:
        report = await runtime.ensure_index()
        if report:
            logger.info(
                "indexed %s chunks from %s documents via %s (%sms)",
                report.chunks,
                report.documents,
                report.provider,
                report.duration_ms,
            )
    except Exception as exc:  # noqa: BLE001 - boot must not hard-fail on the index
        logger.exception("knowledge base ingest failed: %s", exc)

    try:
        yield
    finally:
        await runtime.llm.shutdown()
        closer = getattr(runtime.store, "aclose", None)
        if closer is not None:
            await closer()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Northwind Cloud Support Agent",
        version="1.0.0",
        description=(
            "Streaming chat + live voice customer-support agent with tier-gated RAG, "
            "confidence guardrails and multi-step tool orchestration."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(RateLimitMiddleware, settings=settings)
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["x-request-id", "x-response-time-ms"],
    )

    app.include_router(admin.router)
    app.include_router(chat.router)
    app.include_router(voice.router)
    app.include_router(session.router)

    @app.exception_handler(AgentError)
    async def _agent_error_handler(_: Request, exc: AgentError) -> JSONResponse:
        headers = {"retry-after": str(int(exc.retry_after))} if exc.retry_after else None
        return JSONResponse(
            status_code=exc.http_status if exc.http_status >= 400 else 500,
            content=exc.to_payload(),
            headers=headers,
        )

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error: %s", exc)
        return JSONResponse(
            status_code=500,
            content={
                "code": "internal",
                "message": "Something went wrong on our side.",
                "retryable": False,
            },
        )

    @app.get("/")
    async def root() -> dict[str, str]:
        return {
            "service": "northwind-support-agent",
            "docs": "/docs",
            "health": "/health",
        }

    return app


app = create_app()
