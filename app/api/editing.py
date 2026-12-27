"""AI Editing Decision Plan API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.engines.editing_decisions.decision_engine import (
    generate_editing_plan,
    list_editing_plans,
    load_editing_plan,
)
from app.engines.editing_decisions.models import EditingDecisionPlan
from app.utils.files import validate_uuid

router = APIRouter(prefix="/api/v1/editing", tags=["Editing Decisions"])


class EditingPlanRequest(BaseModel):
    project_id: str
    user_instruction: str = Field(..., min_length=1, max_length=2000)
    footage_profile_id: str | None = None
    reference_profile_id: str | None = None
    title: str = Field(default="", max_length=160)


@router.post("/plan", response_model=EditingDecisionPlan, status_code=201)
def create_editing_plan(body: EditingPlanRequest):
    try:
        return generate_editing_plan(
            project_id=body.project_id,
            user_instruction=body.user_instruction,
            footage_profile_id=body.footage_profile_id,
            reference_profile_id=body.reference_profile_id,
            title=body.title,
        )
    except ValueError as exc:
        msg = str(exc)
        status = 404 if "not found" in msg.lower() else 400
        raise HTTPException(status_code=status, detail=msg) from exc


@router.get("/plans", response_model=dict[str, list[EditingDecisionPlan]])
def get_editing_plans(project_id: str | None = None, limit: int = 50):
    pid = None
    if project_id:
        try:
            pid = validate_uuid(project_id, "project_id")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"plans": list_editing_plans(project_id=pid, limit=limit)}


@router.get("/plans/{plan_id}", response_model=EditingDecisionPlan)
def get_editing_plan(plan_id: str):
    try:
        plan = load_editing_plan(plan_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not plan:
        raise HTTPException(status_code=404, detail="Editing decision plan not found.")
    return plan

