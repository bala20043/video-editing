"""FFmpeg Rendering Pipeline API endpoints (`/api/v1/render`)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.api.projects import _require_project
from app.db.database import get_conn
from app.engines.rendering.export_renderer import export_profile
from app.engines.rendering.models import RenderOutputRecord, RenderProfile, StartRenderRequest
from app.engines.rendering.preview_renderer import preview_profile
from app.engines.rendering.render_manager import (
    create_render_record,
    get_render_by_job,
    list_renders_for_project,
)
from app.engines.timeline.timeline_manager import get_timeline
from app.queue import worker
from app.utils.files import validate_uuid

router = APIRouter(prefix="/api/v1/render", tags=["FFmpeg Rendering"])


def _enqueue_render(project_id: str, profile: RenderProfile, output_name: str | None = None) -> dict:
    with get_conn() as conn:
        proj = _require_project(conn, project_id)
        pid = proj["id"]
    timeline = get_timeline(pid)
    if not timeline.clips:
        raise HTTPException(status_code=400, detail="Timeline has no clips to render.")

    job = worker.enqueue_job(
        pid,
        "render_video",
        {
            "profile": profile.model_dump(),
            "output_name": output_name,
            "timeline_version": timeline.version,
        },
    )
    record = create_render_record(job["id"], pid, timeline.version, profile)
    return {"job": job, "render": record.model_dump()}


@router.post("/{project_id}", status_code=202)
def start_render(project_id: str, body: StartRenderRequest):
    prof = export_profile(body)
    return _enqueue_render(project_id, prof, output_name=body.output_name)


@router.post("/{project_id}/preview", status_code=202)
def start_preview_render(project_id: str):
    return _enqueue_render(project_id, preview_profile())


@router.get("/{project_id}/jobs", response_model=dict[str, list[RenderOutputRecord]])
def list_project_render_jobs(project_id: str, limit: int = 50):
    try:
        return {"renders": list_renders_for_project(project_id, limit=limit)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/jobs/{job_id}")
def get_render_job(job_id: str):
    try:
        jid = validate_uuid(job_id, "job_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    job = worker.get_job(jid)
    if not job:
        raise HTTPException(status_code=404, detail="Render job not found.")
    rec = get_render_by_job(jid)
    return {"job": job, "render": rec.model_dump() if rec else None}


@router.get("/jobs/{job_id}/progress")
def get_render_progress(job_id: str):
    try:
        jid = validate_uuid(job_id, "job_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    job = worker.get_job(jid)
    if not job:
        raise HTTPException(status_code=404, detail="Render job not found.")
    return {
        "job_id": job["id"],
        "status": job["status"],
        "progress": job["progress"],
        "stage": job["stage"],
        "error_message": job["error_message"],
        "updated_at": job["updated_at"],
    }


@router.post("/jobs/{job_id}/cancel")
def cancel_render_job(job_id: str):
    try:
        jid = validate_uuid(job_id, "job_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    job = worker.cancel_job(jid)
    if not job:
        raise HTTPException(status_code=404, detail="Render job not found.")
    return {"job": job}


@router.get("/jobs/{job_id}/output")
def get_render_output(job_id: str):
    try:
        jid = validate_uuid(job_id, "job_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    rec = get_render_by_job(jid)
    if not rec:
        raise HTTPException(status_code=404, detail="Render output record not found.")
    return rec.model_dump()

