from __future__ import annotations

from app.config import Settings
from app.llm.pricing import estimate_cost
from app.rag.retriever import _strip_code_fence


def test_openai_defaults_resolve() -> None:
    s = Settings(_env_file=None, llm_provider="openai", openai_api_key="k")
    assert s.resolved_base_url == "https://api.openai.com/v1"
    assert s.resolved_chat_model == "gpt-4o-mini"
    assert s.resolved_embedding_model == "text-embedding-3-small"
    assert s.supports_stream_usage is True
    assert s.supports_json_mode is True


def test_gemini_defaults_resolve() -> None:
    s = Settings(_env_file=None, llm_provider="gemini", openai_api_key="k")
    assert "generativelanguage.googleapis.com" in s.resolved_base_url
    assert s.resolved_chat_model == "gemini-3.1-flash-lite"
    assert s.resolved_embedding_model == "gemini-embedding-001"
    # Gemini's compatibility layer rejects these OpenAI-only fields.
    assert s.supports_stream_usage is False
    assert s.supports_json_mode is False


def test_explicit_values_override_provider_defaults() -> None:
    s = Settings(
        _env_file=None,
        llm_provider="gemini",
        openai_api_key="k",
        chat_model="gemini-2.5-flash",
        openai_base_url="https://proxy.example/v1/",
    )
    assert s.resolved_chat_model == "gemini-2.5-flash"
    assert s.resolved_base_url == "https://proxy.example/v1"  # trailing slash trimmed


def test_voice_requires_an_openai_realtime_key() -> None:
    openai = Settings(_env_file=None, llm_provider="openai", openai_api_key="k")
    assert openai.voice_enabled is True
    assert openai.resolved_realtime_key == "k"

    gemini = Settings(_env_file=None, llm_provider="gemini", openai_api_key="g")
    assert gemini.voice_enabled is False
    assert gemini.resolved_realtime_key == ""

    both = Settings(_env_file=None, llm_provider="gemini", openai_api_key="g", realtime_api_key="oa")
    assert both.voice_enabled is True
    assert both.resolved_realtime_key == "oa"


def test_gemini_models_are_priced() -> None:
    assert estimate_cost("gemini-2.0-flash", 1_000_000, 0) == 0.10
    assert estimate_cost("gemini-embedding-001", 1_000_000, 0) == 0.0
    # Unknown ids fall back to the prefix match rather than the generic rate.
    assert estimate_cost("gemini-3.1-flash-lite", 1_000_000, 0) == 0.30


def test_code_fence_is_stripped_from_verifier_output() -> None:
    assert _strip_code_fence('```json\n{"score": 0.9}\n```') == '{"score": 0.9}'
    assert _strip_code_fence('{"score": 0.9}') == '{"score": 0.9}'
    assert _strip_code_fence('```\n{"a": 1}\n```') == '{"a": 1}'


def test_bom_prefixed_env_values_are_tolerated() -> None:
    """Dashboards and shell pipes can store a UTF-8 BOM in front of a value.

    Regression: a BOM made LLM_PROVIDER="\ufeffgemini" fail Literal validation
    at import time, crashing the deployed function with an error that read like
    a typo.
    """
    s = Settings(
        _env_file=None,
        llm_provider="\ufeffgemini",
        environment="\ufeffproduction",
        vector_backend="\ufefflocal",
        openai_api_key="  k  ",
    )
    assert s.llm_provider == "gemini"
    assert s.environment == "production"
    assert s.vector_backend == "local"
    assert s.openai_api_key == "k"
