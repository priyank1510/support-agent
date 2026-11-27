"""Typed application settings, loaded from the environment / .env."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

VectorBackend = Literal["local", "qdrant", "pgvector"]
LLMProvider = Literal["openai", "gemini", "compatible"]

#: Per-provider defaults, applied when the matching env vars are left unset.
#: Gemini is reached through its OpenAI-compatible endpoint, so the transport
#: code is shared; only the quirks below differ.
PROVIDER_DEFAULTS: dict[str, dict[str, str]] = {
    "openai": {
        "base_url": "https://api.openai.com/v1",
        "chat_model": "gpt-4o-mini",
        "verifier_model": "gpt-4o-mini",
        "embedding_model": "text-embedding-3-small",
    },
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "chat_model": "gemini-2.0-flash",
        "verifier_model": "gemini-2.0-flash",
        "embedding_model": "text-embedding-004",
    },
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env", "../../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- service -------------------------------------------------------
    app_name: str = "support-agent"
    environment: Literal["local", "staging", "production"] = "local"
    log_level: str = "INFO"
    port: int = 8000
    cors_origins: str = "http://localhost:3000"

    # ---- model provider ------------------------------------------------
    # `gemini` targets Google's OpenAI-compatible endpoint, which has a usable
    # free tier. Leave the model/base-url fields empty to take the provider's
    # defaults from PROVIDER_DEFAULTS.
    llm_provider: LLMProvider = "openai"
    openai_api_key: str = ""
    openai_base_url: str = ""
    chat_model: str = ""
    verifier_model: str = ""
    embedding_model: str = ""

    # Voice is OpenAI Realtime only; Gemini Live is a different (WebSocket)
    # protocol. With llm_provider=gemini, set OPENAI_REALTIME_API_KEY to enable
    # voice, or leave it blank and the UI reports voice as unavailable.
    realtime_model: str = "gpt-4o-realtime-preview-2024-12-17"
    realtime_voice: str = "alloy"
    realtime_api_key: str = ""
    realtime_base_url: str = "https://api.openai.com/v1"

    llm_timeout_seconds: float = 45.0
    llm_max_retries: int = 2

    # ---- agent ---------------------------------------------------------
    max_agent_steps: int = 8
    max_tool_calls_per_turn: int = 10
    agent_temperature: float = 0.2

    # ---- RAG / guardrails ----------------------------------------------
    vector_backend: VectorBackend = "local"
    vector_index_path: str = "./.index/kb.json"
    qdrant_url: str = ""
    qdrant_api_key: str = ""
    qdrant_collection: str = "support_kb"
    pgvector_dsn: str = ""

    chunk_target_tokens: int = 220
    chunk_overlap_tokens: int = 40
    retrieval_top_k: int = 6

    # Cosine similarity below which retrieval is considered unusable.
    confidence_floor: float = 0.28
    # Above this, the agent may answer directly from the retrieved context.
    confidence_answer_threshold: float = 0.38
    # Minimum number of chunks that must clear the floor.
    min_supporting_chunks: int = 1
    # Run a second LLM pass that checks the draft answer against the context.
    enable_grounding_verifier: bool = True
    grounding_min_score: float = 0.6

    # ---- resilience -----------------------------------------------------
    rate_limit_per_minute: int = 30
    rate_limit_burst: int = 10
    session_ttl_seconds: int = 60 * 60 * 4
    max_sessions: int = 500
    simulate_tool_failure_rate: float = 0.0

    @field_validator("cors_origins")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()

    @property
    def cors_origin_list(self) -> list[str]:
        if self.cors_origins.strip() == "*":
            return ["*"]
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def llm_enabled(self) -> bool:
        return bool(self.openai_api_key)

    # ---- provider resolution -------------------------------------------
    def _default(self, key: str) -> str:
        return PROVIDER_DEFAULTS.get(self.llm_provider, PROVIDER_DEFAULTS["openai"])[key]

    @property
    def resolved_base_url(self) -> str:
        return (self.openai_base_url or self._default("base_url")).rstrip("/")

    @property
    def resolved_chat_model(self) -> str:
        return self.chat_model or self._default("chat_model")

    @property
    def resolved_verifier_model(self) -> str:
        return self.verifier_model or self._default("verifier_model")

    @property
    def resolved_embedding_model(self) -> str:
        return self.embedding_model or self._default("embedding_model")

    # ---- provider quirks -------------------------------------------------
    @property
    def supports_stream_usage(self) -> bool:
        """`stream_options.include_usage` is an OpenAI extension.

        Gemini's compatibility layer rejects unknown fields, so it is omitted
        there and token counts are approximated instead.
        """
        return self.llm_provider == "openai"

    @property
    def supports_json_mode(self) -> bool:
        """`response_format: {"type": "json_object"}` support.

        Only used by the grounding verifier, which already parses leniently and
        fails open, so disabling it costs robustness rather than correctness.
        """
        return self.llm_provider == "openai"

    @property
    def voice_enabled(self) -> bool:
        """Voice needs an OpenAI Realtime key specifically.

        With llm_provider=openai the main key doubles as the realtime key.
        """
        return bool(self.realtime_api_key or (self.llm_provider == "openai" and self.openai_api_key))

    @property
    def resolved_realtime_key(self) -> str:
        if self.realtime_api_key:
            return self.realtime_api_key
        return self.openai_api_key if self.llm_provider == "openai" else ""


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
