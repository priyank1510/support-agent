"""Thin, typed OpenAI client.

Deliberately hand-rolled over httpx rather than pulling the vendor SDK:
 * every call runs through one retry/timeout/error-mapping path,
 * token usage and cost are accounted at the call site,
 * swapping providers means editing one file.
"""

from __future__ import annotations

import asyncio
import json
import random
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx

from ..config import Settings, get_settings
from ..errors import LLMBadResponse, LLMRateLimited, LLMTimeout, LLMUnavailable
from ..schemas import Usage
from .pricing import estimate_cost

_RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}


@dataclass
class ChatChunk:
    """One incremental piece of a streamed completion."""

    content_delta: str = ""
    tool_calls_delta: list[dict[str, Any]] = field(default_factory=list)
    finish_reason: str | None = None


@dataclass
class ChatResult:
    content: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    finish_reason: str | None = None
    usage: Usage = field(default_factory=Usage)
    model: str = ""


class LLMClient:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._client: httpx.AsyncClient | None = None

    # -- lifecycle -------------------------------------------------------
    async def startup(self) -> None:
        self._client = httpx.AsyncClient(
            base_url=self.settings.resolved_base_url,
            timeout=httpx.Timeout(self.settings.llm_timeout_seconds, connect=10.0),
            headers={"Authorization": f"Bearer {self.settings.openai_api_key}"},
        )

    async def shutdown(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise LLMUnavailable("LLM client not initialised")
        return self._client

    # -- helpers ---------------------------------------------------------
    def _guard(self) -> None:
        if not self.settings.llm_enabled:
            raise LLMUnavailable(
                "OPENAI_API_KEY is not configured",
                user_message="No model credentials are configured on the server.",
            )

    @staticmethod
    def _backoff(attempt: int, retry_after: str | None) -> float:
        if retry_after:
            try:
                return min(float(retry_after), 10.0)
            except ValueError:
                pass
        return min(0.5 * (2**attempt) + random.random() * 0.25, 8.0)

    @staticmethod
    def _map_status(status: int, body: str) -> Exception:
        if status == 429:
            return LLMRateLimited(f"429 from provider: {body[:200]}")
        if status in (408, 504):
            return LLMTimeout(f"{status} from provider")
        if status >= 500:
            return LLMUnavailable(f"{status} from provider: {body[:200]}")
        return LLMBadResponse(f"{status} from provider: {body[:300]}")

    # -- completions -----------------------------------------------------
    async def complete(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        temperature: float | None = None,
        response_format: dict[str, Any] | None = None,
        max_tokens: int | None = None,
    ) -> ChatResult:
        """Non-streaming completion with retries."""
        self._guard()
        model = model or self.settings.resolved_chat_model
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": self.settings.agent_temperature if temperature is None else temperature,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice or "auto"
        if response_format and self.settings.supports_json_mode:
            payload["response_format"] = response_format
        if max_tokens:
            payload["max_tokens"] = max_tokens

        last: Exception = LLMUnavailable("no attempt made")
        for attempt in range(self.settings.llm_max_retries + 1):
            try:
                resp = await self.client.post("/chat/completions", json=payload)
            except httpx.TimeoutException as exc:
                last = LLMTimeout(str(exc))
            except httpx.HTTPError as exc:
                last = LLMUnavailable(str(exc))
            else:
                if resp.status_code in _RETRY_STATUS:
                    last = self._map_status(resp.status_code, resp.text)
                    if attempt < self.settings.llm_max_retries:
                        await asyncio.sleep(
                            self._backoff(attempt, resp.headers.get("retry-after"))
                        )
                        continue
                    raise last
                if resp.status_code >= 400:
                    raise self._map_status(resp.status_code, resp.text)
                return self._parse_completion(resp.json(), model)

            if attempt < self.settings.llm_max_retries:
                await asyncio.sleep(self._backoff(attempt, None))
        raise last

    @staticmethod
    def _parse_completion(body: dict[str, Any], model: str) -> ChatResult:
        try:
            choice = body["choices"][0]
            msg = choice.get("message", {})
        except (KeyError, IndexError) as exc:  # pragma: no cover - provider contract
            raise LLMBadResponse(f"unexpected completion shape: {exc}") from exc

        raw_usage = body.get("usage") or {}
        prompt_tokens = int(raw_usage.get("prompt_tokens", 0))
        completion_tokens = int(raw_usage.get("completion_tokens", 0))
        return ChatResult(
            content=msg.get("content") or "",
            tool_calls=msg.get("tool_calls") or [],
            finish_reason=choice.get("finish_reason"),
            model=model,
            usage=Usage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=int(raw_usage.get("total_tokens", prompt_tokens + completion_tokens)),
                cost_usd=estimate_cost(model, prompt_tokens, completion_tokens),
            ),
        )

    async def stream(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        temperature: float | None = None,
    ) -> AsyncIterator[ChatChunk | ChatResult]:
        """Yield `ChatChunk`s, then a final `ChatResult` with assembled state.

        Retries only happen *before* the first byte: once tokens have been shown
        to the user, re-running the call would duplicate output, so a mid-stream
        failure is surfaced to the caller instead.
        """
        self._guard()
        model = model or self.settings.resolved_chat_model
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
            "temperature": self.settings.agent_temperature if temperature is None else temperature,
        }
        if self.settings.supports_stream_usage:
            # OpenAI extension; Gemini's compatibility layer rejects it.
            payload["stream_options"] = {"include_usage": True}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice or "auto"

        content_parts: list[str] = []
        tool_acc: dict[int, dict[str, Any]] = {}
        finish_reason: str | None = None
        usage = Usage()
        started = False

        for attempt in range(self.settings.llm_max_retries + 1):
            try:
                async with self.client.stream(
                    "POST", "/chat/completions", json=payload
                ) as resp:
                    if resp.status_code >= 400:
                        body = (await resp.aread()).decode("utf-8", "replace")
                        err = self._map_status(resp.status_code, body)
                        if resp.status_code in _RETRY_STATUS and attempt < self.settings.llm_max_retries:
                            await asyncio.sleep(
                                self._backoff(attempt, resp.headers.get("retry-after"))
                            )
                            continue  # retry the whole call
                        raise err

                    async for line in resp.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            event = json.loads(data)
                        except json.JSONDecodeError:
                            continue

                        if event.get("usage"):
                            u = event["usage"]
                            pt = int(u.get("prompt_tokens", 0))
                            ct = int(u.get("completion_tokens", 0))
                            usage = Usage(
                                prompt_tokens=pt,
                                completion_tokens=ct,
                                total_tokens=int(u.get("total_tokens", pt + ct)),
                                cost_usd=estimate_cost(model, pt, ct),
                            )

                        for choice in event.get("choices", []):
                            delta = choice.get("delta") or {}
                            if choice.get("finish_reason"):
                                finish_reason = choice["finish_reason"]

                            text = delta.get("content") or ""
                            tc_delta = delta.get("tool_calls") or []
                            for tc in tc_delta:
                                idx = tc.get("index", 0)
                                slot = tool_acc.setdefault(
                                    idx,
                                    {
                                        "id": tc.get("id", ""),
                                        "type": "function",
                                        "function": {"name": "", "arguments": ""},
                                    },
                                )
                                if tc.get("id"):
                                    slot["id"] = tc["id"]
                                fn = tc.get("function") or {}
                                if fn.get("name"):
                                    slot["function"]["name"] += fn["name"]
                                if fn.get("arguments"):
                                    slot["function"]["arguments"] += fn["arguments"]
                                # Preserve provider-specific fields verbatim.
                                # Gemini 3 attaches `extra_content.google.
                                # thought_signature` to each function call and
                                # rejects the follow-up request if it is not
                                # echoed back, so dropping unknown keys breaks
                                # every multi-step tool chain on that provider.
                                for key, value in tc.items():
                                    if key in ("index", "id", "type", "function"):
                                        continue
                                    if isinstance(value, dict) and isinstance(
                                        slot.get(key), dict
                                    ):
                                        slot[key].update(value)
                                    else:
                                        slot[key] = value

                            if text or tc_delta:
                                started = True
                                if text:
                                    content_parts.append(text)
                                yield ChatChunk(
                                    content_delta=text,
                                    tool_calls_delta=tc_delta,
                                    finish_reason=choice.get("finish_reason"),
                                )

                    # stream completed cleanly
                    if usage.total_tokens == 0:
                        # Providers that omit usage on stream: approximate.
                        approx_out = max(1, len("".join(content_parts)) // 4)
                        approx_in = max(1, sum(len(str(m)) for m in messages) // 4)
                        usage = Usage(
                            prompt_tokens=approx_in,
                            completion_tokens=approx_out,
                            total_tokens=approx_in + approx_out,
                            cost_usd=estimate_cost(model, approx_in, approx_out),
                        )
                    yield ChatResult(
                        content="".join(content_parts),
                        tool_calls=[tool_acc[k] for k in sorted(tool_acc)],
                        finish_reason=finish_reason,
                        usage=usage,
                        model=model,
                    )
                    return
            except httpx.TimeoutException as exc:
                if started or attempt >= self.settings.llm_max_retries:
                    raise LLMTimeout(str(exc)) from exc
                await asyncio.sleep(self._backoff(attempt, None))
            except httpx.HTTPError as exc:
                if started or attempt >= self.settings.llm_max_retries:
                    raise LLMUnavailable(str(exc)) from exc
                await asyncio.sleep(self._backoff(attempt, None))

        raise LLMUnavailable("exhausted retries before first token")

    # -- embeddings ------------------------------------------------------
    async def embed(self, texts: list[str], model: str | None = None) -> tuple[list[list[float]], Usage]:
        self._guard()
        model = model or self.settings.resolved_embedding_model
        for attempt in range(self.settings.llm_max_retries + 1):
            try:
                resp = await self.client.post(
                    "/embeddings", json={"model": model, "input": texts}
                )
            except httpx.TimeoutException as exc:
                if attempt >= self.settings.llm_max_retries:
                    raise LLMTimeout(str(exc)) from exc
            except httpx.HTTPError as exc:
                if attempt >= self.settings.llm_max_retries:
                    raise LLMUnavailable(str(exc)) from exc
            else:
                if resp.status_code in _RETRY_STATUS and attempt < self.settings.llm_max_retries:
                    await asyncio.sleep(self._backoff(attempt, resp.headers.get("retry-after")))
                    continue
                if resp.status_code >= 400:
                    raise self._map_status(resp.status_code, resp.text)
                body = resp.json()
                vectors = [item["embedding"] for item in body["data"]]
                pt = int((body.get("usage") or {}).get("prompt_tokens", 0))
                return vectors, Usage(
                    prompt_tokens=pt,
                    total_tokens=pt,
                    cost_usd=estimate_cost(model, pt, 0),
                )
            await asyncio.sleep(self._backoff(attempt, None))
        raise LLMUnavailable("embedding retries exhausted")

    # -- realtime --------------------------------------------------------
    async def create_realtime_session(self, body: dict[str, Any]) -> dict[str, Any]:
        """Mint an ephemeral client secret for the browser's WebRTC connection.

        Voice always goes to OpenAI Realtime, even when chat is served by another
        provider, so this call uses its own key and base URL rather than the
        shared client.
        """
        key = self.settings.resolved_realtime_key
        if not key:
            raise LLMUnavailable(
                "no realtime credentials configured",
                user_message=(
                    "Voice mode needs an OpenAI Realtime API key. Set "
                    "OPENAI_REALTIME_API_KEY on the server to enable it."
                ),
            )
        try:
            resp = await self.client.post(
                f"{self.settings.realtime_base_url.rstrip('/')}/realtime/sessions",
                json=body,
                headers={
                    "OpenAI-Beta": "realtime=v1",
                    "Authorization": f"Bearer {key}",
                },
            )
        except httpx.TimeoutException as exc:
            raise LLMTimeout(str(exc)) from exc
        except httpx.HTTPError as exc:
            raise LLMUnavailable(str(exc)) from exc
        if resp.status_code >= 400:
            raise self._map_status(resp.status_code, resp.text)
        return resp.json()
