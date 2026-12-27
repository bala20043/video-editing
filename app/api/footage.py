"""Raw Footage Intelligence API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.api.projects import _require_project
from app.db.database import get_conn
from app.engines.footage_intel.footage_analyzer import list_footage_profiles, load_footage_profile
from app.engines.footage_intel.models import FootageAnalysisProfile
from app.queue import worker
from app.schemas.models import JobResponse
from app.utils.files import validate_uuid

router = APIRouter(prefix="/api/v1/footage", tags=["Footage Intelligence"])


class FootageAnalyseRequest(BaseModel):
    project_id: str
    asset_ids: list[str] | None = Field(default=None, max_length=20)
    profile_name: str = Field(default="", max_length=120)
    scene_threshold: float = Field(default=10.0, ge=2.0, le=50.0)


@router.post("/analyse", response_model=JobResponse, status_code=202)
def start_footage_analysis(body: FootageAnalyseRequest):
    with get_conn() as conn:
        proj = _require_project(conn, body.project_id)
        pid = proj["id"]
        valid_ids: list[str] | None = None
        if body.asset_ids is not None:
            if not body.asset_ids:
                raise HTTPException(status_code=400, detail="asset_ids cannot be empty when supplied.")
            valid_ids = []
            for raw_aid in body.asset_ids:
                try:
                    aid = validate_uuid(raw_aid, "asset_id")
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
                row = conn.execute(
                    "SELECT id, role FROM media_assets WHERE id = ? AND project_id = ?",
                    (aid, pid),
                ).fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail=f"Raw asset '{aid}' not found in project.")
                if row["role"] != "raw":
                    raise HTTPException(status_code=400, detail=f"Asset '{aid}' has role '{row['role']}'; expected 'raw'.")
                valid_ids.append(aid)
        else:
            cnt = conn.execute(
                "SELECT COUNT(*) FROM media_assets WHERE project_id = ? AND role = 'raw'",
                (pid,),
            ).fetchone()[0]
            if cnt == 0:
                raise HTTPException(status_code=404, detail="No raw footage assets found in project.")

    return worker.enqueue_job(
        pid,
        "footage_analysis",
        {
            "asset_ids": valid_ids,
            "profile_name": body.profile_name.strip(),
            "scene_threshold": body.scene_threshold,
        },
    )


@router.get("/profiles", response_model=dict[str, list[FootageAnalysisProfile]])
def get_footage_profiles(project_id: str | None = None, limit: int = 50):
    pid = None
    if project_id:
        try:
            pid = validate_uuid(project_id, "project_id")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"profiles": list_footage_profiles(project_id=pid, limit=limit)}


@router.get("/profiles/{profile_id}", response_model=FootageAnalysisProfile)
def get_footage_profile(profile_id: str):
    try:
        prof = load_footage_profile(profile_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not prof:
        raise HTTPException(status_code=404, detail="Footage profile not found.")
    return prof

