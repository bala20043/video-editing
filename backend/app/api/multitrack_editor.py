"""FastAPI routes for Phase 3: Manual Multi-Track Video Editor."""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.services import multitrack_editor as svc

router = APIRouter(prefix="/api/projects", tags=["Multi-Track Editor"])

CHUNK_BYTES = 1024 * 1024


class CreateProjectRequest(BaseModel):
    name: str = "Untitled Multi-Track Project"
    aspect_ratio: str = "16:9"
    resolution: str = "720p"


class UpdateProjectRequest(BaseModel):
    name: str | None = None
    aspect_ratio: str | None = None
    resolution: str | None = None
    clips: list[dict[str, Any]] | None = None
    undo_stack: list[Any] | None = None
    redo_stack: list[Any] | None = None


@router.post("", status_code=201)
def create_project(payload: CreateProjectRequest):
    try:
        return svc.create_project(name=payload.name, aspect_ratio=payload.aspect_ratio, resolution=payload.resolution)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("")
def list_projects():
    return {"projects": svc.list_projects()}


@router.get("/{project_id}")
def get_project(project_id: str):
    try:
        proj = svc.get_project(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found.")
    return proj


@router.put("/{project_id}")
def save_project(project_id: str, payload: UpdateProjectRequest):
    try:
        proj = svc.update_project(project_id, payload.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found.")
    return proj


@router.post("/{project_id}/history/{action}")
def apply_project_history(project_id: str, action: str):
    if action not in {"undo", "redo"}:
        raise HTTPException(status_code=404, detail="History action not found.")
    try:
        proj = svc.apply_history(project_id, action)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found.")
    return proj


@router.delete("/{project_id}")
def remove_project(project_id: str):
    try:
        ok = svc.delete_project(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not ok:
        raise HTTPException(status_code=404, detail="Project not found.")
    return {"deleted": True, "project_id": project_id}


@router.post("/{project_id}/assets", status_code=201)
async def upload_asset(project_id: str, file: UploadFile = File(...)):
    try:
        proj = svc.get_project(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found.")
        orig_name = Path(file.filename or "").name
        ext = Path(orig_name).suffix.lower()
        if ext not in svc.ALLOWED_EXTS:
            raise ValueError(f"Unsupported format '{ext}'. Allowed: {', '.join(sorted(svc.ALLOWED_EXTS))}")

        assets_dir = svc._safe_project_dir(project_id) / "assets"
        assets_dir.mkdir(parents=True, exist_ok=True)
        safe_name = f"media-{uuid.uuid4().hex[:8]}{ext}"
        dest = assets_dir / safe_name
        size = 0
        with dest.open("wb") as out_f:
            while True:
                chunk = await file.read(CHUNK_BYTES)
                if not chunk:
                    break
                size += len(chunk)
                if size > svc.MAX_ASSET_BYTES:
                    dest.unlink(missing_ok=True)
                    raise ValueError("File exceeds 150 MB limit.")
                out_f.write(chunk)
        if size == 0:
            dest.unlink(missing_ok=True)
            raise ValueError("Uploaded file is empty.")

        try:
            return svc.register_asset(project_id, dest, orig_name, size)
        except Exception:
            dest.unlink(missing_ok=True)
            raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{project_id}/assets/{filename}")
def serve_asset(project_id: str, filename: str):
    try:
        target = svc.get_asset_file(project_id, filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not target:
        raise HTTPException(status_code=404, detail="Asset not found.")
    return FileResponse(path=target)


@router.post("/{project_id}/export", status_code=202)
def export_project(project_id: str, payload: UpdateProjectRequest | None = None):
    try:
        if payload:
            svc.update_project(project_id, payload.model_dump(exclude_none=True))
        return svc.queue_project_export(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{project_id}/export")
def export_status(project_id: str):
    try:
        return svc.get_export_status(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{project_id}/export/preview")
def export_preview(project_id: str):
    try:
        out = svc.get_export_file(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not out:
        raise HTTPException(status_code=404, detail="Exported video not found.")
    return FileResponse(path=out, media_type="video/mp4")


@router.get("/{project_id}/export/download")
def export_download(project_id: str):
    try:
        out = svc.get_export_file(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not out:
        raise HTTPException(status_code=404, detail="Exported video not found.")
    return FileResponse(path=out, media_type="video/mp4", filename=f"framelab-{project_id}.mp4")

