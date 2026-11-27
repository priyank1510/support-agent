from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import create_app
from app.middleware import SlidingWindowRateLimiter


@pytest.fixture
def client(tmp_path, monkeypatch):
    get_settings.cache_clear()
    settings = Settings(
        _env_file=None,
        openai_api_key="",
        vector_index_path=str(tmp_path / "kb.json"),
        enable_grounding_verifier=False,
        rate_limit_per_minute=5,
        rate_limit_burst=3,
    )
    monkeypatch.setattr("app.main.get_settings", lambda: settings)
    monkeypatch.setattr("app.runtime.get_settings", lambda: settings)
    with TestClient(create_app()) as test_client:
        yield test_client
    get_settings.cache_clear()


def test_health_reports_index_and_guardrails(client) -> None:
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["indexed_chunks"] > 0
    assert body["vector_backend"] == "local"
    assert body["guardrails"]["confidence_floor"] > 0


def test_kb_search_probe(client) -> None:
    body = client.get("/api/kb/search", params={"q": "refund limit", "tier": "pro"}).json()
    assert "confidence" in body
    assert isinstance(body["chunks"], list)


def test_demo_customers_are_exposed(client) -> None:
    customers = client.get("/api/demo/customers").json()["customers"]
    assert {c["tier"] for c in customers} == {"pro", "starter", "enterprise", "free"}


def test_session_lifecycle(client) -> None:
    session_id = client.post("/api/session").json()["session_id"]
    body = client.get(f"/api/session/{session_id}").json()
    assert body["session_id"] == session_id
    assert body["identity_verified"] is False


def test_missing_session_is_404(client) -> None:
    response = client.get("/api/session/sess_does_not_exist")
    assert response.status_code == 404
    assert response.json()["code"] == "session_not_found"


def test_chat_stream_emits_sse_frames_without_a_model_key(client) -> None:
    with client.stream(
        "POST", "/api/chat/stream", json={"message": "hi there"}
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        body = "".join(response.iter_text())
    # No API key configured: the agent must degrade into an escalation, not a 500.
    assert "event: session" in body
    assert "event: done" in body


def test_rate_limiter_blocks_a_burst() -> None:
    limiter = SlidingWindowRateLimiter(per_minute=5, burst=3)
    results = [limiter.check("1.2.3.4")[0] for _ in range(6)]
    assert results[:3] == [True, True, True]
    assert False in results[3:]


def test_rate_limiter_is_per_client() -> None:
    limiter = SlidingWindowRateLimiter(per_minute=2, burst=2)
    assert limiter.check("a")[0] is True
    assert limiter.check("b")[0] is True
    assert limiter.check("a")[0] is True
    assert limiter.check("a")[0] is False
