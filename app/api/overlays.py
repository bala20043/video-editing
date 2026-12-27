"""Remotion Kinetic Overlays API endpoints (`/api/v1/overlays`)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.api.projects import _require_project
from app.db.database import get_conn
from app.engines.overlays.models import (
    OverlayCreateRequest,
    OverlayPreviewRequest,
    OverlaySpec,
    OverlayUpdateRequest,
)
from app.engines.overlays.overlay_store import (
    create_overlay,
    delete_overlay,
    get_overlay,
    list_overlays,
    update_overlay,
)
from app.engines.overlays.templates import TEMPLATES
from app.queue import worker
from app.utils.files import validate_uuid

router = APIRouter(prefix="/api/v1/overlays", tags=["Remotion Kinetic Overlays"])


@router.get("/templates")
def get_overlay_templates():
    return {"templates": list(TEMPLATES.keys()), "definitions": TEMPLATES}


@router.get("/{project_id}", response_model=dict[str, list[OverlaySpec]])
def list_project_overlays(project_id: str):
    try:
        return {"overlays": list_overlays(project_id)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{project_id}", response_model=OverlaySpec, status_code=201)
def create_project_overlay(project_id: str, body: OverlayCreateRequest):
    try:
        return create_overlay(project_id, body)
    except ValueError as exc:
        msg = str(exc)
        raise HTTPException(status_code=404 if "not found" in msg.lower() else 400, detail=msg) from exc


@router.patch("/{project_id}/{overlay_id}", response_model=OverlaySpec)
def patch_project_overlay(project_id: str, overlay_id: str, body: OverlayUpdateRequest):
    try:
        updated = update_overlay(project_id, overlay_id, body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="Overlay not found.")
    return updated


@router.delete("/{project_id}/{overlay_id}")
def delete_project_overlay(project_id: str, overlay_id: str):
    try:
        deleted = delete_overlay(project_id, overlay_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Overlay not found.")
    return {"deleted": True, "overlay_id": overlay_id}


@router.post("/{project_id}/preview", status_code=202)
def queue_overlay_preview(project_id: str, body: OverlayPreviewRequest):
    with get_conn() as conn:
        proj = _require_project(conn, project_id)
        pid = proj["id"]
    if body.overlay_id:
        if not get_overlay(pid, body.overlay_id):
            raise HTTPException(status_code=404, detail="Overlay not found.")
    elif not list_overlays(pid):
        raise HTTPException(status_code=400, detail="Project has no overlays to preview.")

    job = worker.enqueue_job(
        pid,
        "overlay_preview",
        {
            "overlay_id": body.overlay_id,
            "width": body.width,
            "height": body.height,
            "fps": body.fps,
        },
    )
    return {"job": job}


@router.get("/jobs/{job_id}")
def get_overlay_job(job_id: str):
    try:
        jid = validate_uuid(job_id, "job_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    job = worker.get_job(jid)
    if not job:
        raise HTTPException(status_code=404, detail="Overlay job not found.")
    return {"job": job}

