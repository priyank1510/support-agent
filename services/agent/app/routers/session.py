"""Session inspection endpoints backing the observability drawer."""

from __future__ import annotations

from fastapi import APIRouter, Request

from ..tools.crm import get_crm

router = APIRouter(prefix="/api/session", tags=["session"])


@router.post("")
async def create_session(request: Request):  # type: ignore[no-untyped-def]
    session = request.app.state.runtime.sessions.create()
    return {"session_id": session.id}


@router.get("/{session_id}")
async def get_session(request: Request, session_id: str):  # type: ignore[no-untyped-def]
    session = request.app.state.runtime.sessions.get(session_id)
    return session.to_public()


@router.get("/{session_id}/messages")
async def get_messages(request: Request, session_id: str):  # type: ignore[no-untyped-def]
    session = request.app.state.runtime.sessions.get(session_id)
    return {"messages": [m.model_dump() for m in session.messages]}


@router.get("/{session_id}/audit")
async def get_audit(request: Request, session_id: str):  # type: ignore[no-untyped-def]
    session = request.app.state.runtime.sessions.get(session_id)
    crm = get_crm()
    return {
        "actions": session.actions,
        "tickets": crm.tickets_for(session.customer_id or ""),
        "refunds": crm.refunds_for(session.customer_id or ""),
    }
