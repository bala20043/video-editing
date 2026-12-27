"""Antigravity-style FrameLab Agent API endpoints (Chat, Activity, Tools, Approval, Cancel, SSE)."""

from __future__ import annotations

import asyncio
import json
from typing import AsyncIterator

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.agent.models import (
    AgentActivityEvent,
    AgentApproveRequest,
    AgentChatRequest,
    AgentRunResponse,
    ToolDefinition,
)
from app.agent.service import (
    approve_run,
    cancel_run,
    create_chat_run,
    get_conversation,
    get_run,
    get_run_events,
    list_conversations,
)
from app.agent.tool_registry import list_tool_definitions
from app.utils.files import validate_uuid

router = APIRouter(prefix="/api/v1/agent", tags=["FrameLab AI Agent"])


@router.get("/tools", response_model=dict[str, list[ToolDefinition]])
def get_registered_tools():
    return {"tools": list_tool_definitions()}


@router.post("/chat", response_model=AgentRunResponse, status_code=202)
def agent_chat(body: AgentChatRequest):
    try:
        return create_chat_run(
            project_id=body.project_id,
            instruction=body.instruction,
            conversation_id=body.conversation_id,
        )
    except ValueError as exc:
        msg = str(exc)
        status = 404 if "not found" in msg.lower() else 400
        raise HTTPException(status_code=status, detail=msg) from exc


@router.get("/conversations")
def get_conversations(project_id: str | None = None, limit: int = 50):
    try:
        return {"conversations": list_conversations(project_id=project_id, limit=limit)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/conversations/{conversation_id}")
def get_conversation_detail(conversation_id: str):
    try:
        conv = get_conversation(conversation_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conv


@router.get("/runs/{run_id}", response_model=AgentRunResponse)
def get_agent_run(run_id: str):
    try:
        run = get_run(run_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not run:
        raise HTTPException(status_code=404, detail="Agent run not found.")
    return run


@router.get("/runs/{run_id}/events", response_model=dict[str, list[AgentActivityEvent]])
def get_agent_run_events(run_id: str, after_id: int = 0):
    try:
        if not get_run(run_id):
            raise HTTPException(status_code=404, detail="Agent run not found.")
        return {"events": get_run_events(run_id, after_id=after_id)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/runs/{run_id}/stream")
async def stream_agent_run_events(run_id: str):
    """Server-Sent Events stream for real-time Antigravity-style agent activity."""
    try:
        rid = validate_uuid(run_id, "run_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not get_run(rid):
        raise HTTPException(status_code=404, detail="Agent run not found.")

    async def _gen() -> AsyncIterator[str]:
        last_id = 0
        for _ in range(160):
            events = get_run_events(rid, after_id=last_id)
            for ev in events:
                last_id = ev["id"]
                yield f"event: {ev['event_type']}\ndata: {json.dumps(ev)}\n\n"
            run = get_run(rid)
            if run and run["status"] in {"completed", "failed", "cancelled", "awaiting_approval"}:
                yield f"event: done\ndata: {json.dumps(run)}\n\n"
                return
            await asyncio.sleep(0.25)

    return StreamingResponse(_gen(), media_type="text/event-stream")


@router.post("/runs/{run_id}/approve", response_model=AgentRunResponse)
def approve_agent_run(run_id: str, body: AgentApproveRequest):
    try:
        run = approve_run(run_id, decision=body.decision, note=body.note)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not run:
        raise HTTPException(status_code=404, detail="Agent run not found.")
    return run


@router.post("/runs/{run_id}/cancel", response_model=AgentRunResponse)
def cancel_agent_run(run_id: str):
    try:
        run = cancel_run(run_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not run:
        raise HTTPException(status_code=404, detail="Agent run not found.")
    return run

