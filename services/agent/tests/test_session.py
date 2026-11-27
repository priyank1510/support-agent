from __future__ import annotations

import time

import pytest

from app.errors import SessionNotFound
from app.schemas import Message
from app.session.store import MAX_HISTORY_MESSAGES, SessionStore


def test_sessions_expire_after_ttl() -> None:
    store = SessionStore(ttl_seconds=1, max_sessions=10)
    session = store.create()
    session.updated_at = time.time() - 5
    with pytest.raises(SessionNotFound):
        store.get(session.id)


def test_stale_client_id_starts_a_fresh_conversation() -> None:
    store = SessionStore(ttl_seconds=60, max_sessions=10)
    session = store.get_or_create("sess_from_last_week")
    assert session.id == "sess_from_last_week"
    assert session.messages == []


def test_history_window_is_bounded() -> None:
    store = SessionStore(ttl_seconds=60, max_sessions=10)
    session = store.create()
    for i in range(MAX_HISTORY_MESSAGES + 15):
        session.append(Message(role="user", content=f"m{i}"))
    assert len(session.messages) == MAX_HISTORY_MESSAGES
    assert session.messages[-1].content.endswith(str(MAX_HISTORY_MESSAGES + 14))


def test_identity_and_actions_feed_the_prompt() -> None:
    store = SessionStore(ttl_seconds=60, max_sessions=10)
    session = store.create()
    assert "NOT yet verified" in session.identity_summary()

    session.set_identity(
        customer_id="CUST-1",
        name="Dana",
        tier="pro",
        contract_status="active",
        company="Brightloom",
    )
    assert "Dana" in session.identity_summary()
    assert "pro" in session.identity_summary()

    session.record_action("refund", {"refund_id": "RF-1", "amount_usd": 10})
    assert "RF-1" in session.action_summary()


def test_oldest_sessions_are_evicted_over_the_cap() -> None:
    store = SessionStore(ttl_seconds=600, max_sessions=3)
    ids = []
    for _ in range(5):
        session = store.create()
        ids.append(session.id)
        time.sleep(0.002)
    assert store.count() <= 3
    with pytest.raises(SessionNotFound):
        store.get(ids[0])
