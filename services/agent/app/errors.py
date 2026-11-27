"""Error taxonomy shared by the orchestrator, tools and the HTTP layer.

Every failure the user can observe maps onto one of these codes so the UI can
render a specific recovery state instead of a generic "something went wrong".
"""

from __future__ import annotations

from typing import Any, Literal

ErrorCode = Literal[
    "llm_timeout",
    "llm_rate_limited",
    "llm_unavailable",
    "llm_bad_response",
    "tool_failed",
    "tool_timeout",
    "tool_not_found",
    "retrieval_failed",
    "low_confidence",
    "rate_limited",
    "session_not_found",
    "bad_request",
    "internal",
]

#: Codes where retrying the exact same request is reasonable.
RETRYABLE: frozenset[str] = frozenset(
    {"llm_timeout", "llm_rate_limited", "llm_unavailable", "tool_timeout", "retrieval_failed"}
)


class AgentError(Exception):
    """Base class for everything the agent raises on purpose."""

    code: ErrorCode = "internal"
    http_status: int = 500
    user_message: str = "Something went wrong on our side."

    def __init__(
        self,
        message: str | None = None,
        *,
        user_message: str | None = None,
        details: dict[str, Any] | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message or self.user_message)
        self.message = message or self.user_message
        if user_message:
            self.user_message = user_message
        self.details = details or {}
        self.retry_after = retry_after

    @property
    def retryable(self) -> bool:
        return self.code in RETRYABLE

    def to_payload(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.user_message,
            "detail": self.message,
            "retryable": self.retryable,
            "retry_after": self.retry_after,
            "details": self.details,
        }


class LLMTimeout(AgentError):
    code = "llm_timeout"
    http_status = 504
    user_message = "The assistant took too long to respond. You can retry that message."


class LLMRateLimited(AgentError):
    code = "llm_rate_limited"
    http_status = 429
    user_message = "The model provider is rate limiting us. Try again in a few seconds."


class LLMUnavailable(AgentError):
    code = "llm_unavailable"
    http_status = 503
    user_message = "The assistant is temporarily unreachable."


class LLMBadResponse(AgentError):
    code = "llm_bad_response"
    http_status = 502
    user_message = "The assistant returned an unusable response."


class ToolFailed(AgentError):
    code = "tool_failed"
    http_status = 200  # surfaced inside the stream, not as an HTTP failure
    user_message = "An internal system call failed."


class ToolTimeout(ToolFailed):
    code = "tool_timeout"
    user_message = "An internal system call timed out."


class ToolNotFound(AgentError):
    code = "tool_not_found"
    http_status = 400
    user_message = "Unknown tool."


class RetrievalFailed(AgentError):
    code = "retrieval_failed"
    http_status = 503
    user_message = "The knowledge base is unavailable right now."


class LowConfidence(AgentError):
    code = "low_confidence"
    http_status = 200
    user_message = "I could not find grounded support for that question."


class RateLimited(AgentError):
    code = "rate_limited"
    http_status = 429
    user_message = "You are sending messages too quickly. Give it a moment."


class SessionNotFound(AgentError):
    code = "session_not_found"
    http_status = 404
    user_message = "That conversation has expired. Start a new one."


class BadRequest(AgentError):
    code = "bad_request"
    http_status = 400
    user_message = "The request was malformed."
