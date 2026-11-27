"""Typed application settings, loaded from the environment / .env."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

VectorBackend = Literal["local", "qdrant", "pgvector"]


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
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    chat_model: str = "gpt-4o-mini"
    verifier_model: str = "gpt-4o-mini"
    embedding_model: str = "text-embedding-3-small"
    realtime_model: str = "gpt-4o-realtime-preview-2024-12-17"
    realtime_voice: str = "alloy"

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


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
