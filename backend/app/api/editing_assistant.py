"""FastAPI routes for Phase 5: AI Editing Assistant."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services import editing_assistant as svc

router = APIRouter(prefix="/api/assistant", tags=["AI Editing Assistant"])


class PlanRequest(BaseModel):
    project_id: str
    instruction: str = Field(..., min_length=1, max_length=600)
    selected_clip_id: str | None = None
    playhead: float = 0.0


class ApplyRequest(BaseModel):
    project_id: str
    operations: list[dict[str, Any]]


@router.get("/options")
def assistant_options():
    return svc.get_options()


@router.post("/plan")
def assistant_plan(payload: PlanRequest):
    try:
        return svc.plan_edit(
            payload.project_id,
            payload.instruction,
            selected_clip_id=payload.selected_clip_id,
            playhead=payload.playhead,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/apply")
def assistant_apply(payload: ApplyRequest):
    try:
        return svc.apply_edit(payload.project_id, payload.operations)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

