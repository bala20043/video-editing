"""FastAPI routes for Phase 2: Reference-Based AI Video Editing."""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.services import style_editing as svc

router = APIRouter(prefix="/api/style", tags=["Reference-Based AI Editing"])

CHUNK_BYTES = 1024 * 1024  # 1 MB streaming chunks


class ProfileUpdateRequest(BaseModel):
    name: str | None = None
    aspect_ratio: str | None = None
    pacing: dict[str, Any] | None = None
    color_grade: dict[str, Any] | None = None
    transitions: dict[str, Any] | None = None
    captions: dict[str, Any] | None = None


class EditRenderRequest(BaseModel):
    segments: list[dict[str, Any]] | None = None
    aspect_ratio: str | None = None
    resolution: str | None = None


async def _stream_save_videos(
    files: list[UploadFile],
    dest_dir: Path,
    *,
    max_files: int,
    prefix: str,
) -> list[tuple[Path, str]]:
    valid = [f for f in files if f.filename]
    if not valid:
        raise ValueError("Upload at least 1 video file.")
    if len(valid) > max_files:
        raise ValueError(f"A maximum of {max_files} video files is allowed.")

    dest_dir.mkdir(parents=True, exist_ok=True)
    saved: list[tuple[Path, str]] = []
    total_bytes = 0

    for idx, item in enumerate(valid, start=1):
        orig_name = Path(item.filename or "").name
        ext = Path(orig_name).suffix.lower()
        if ext not in svc.ALLOWED_VIDEO_EXTS:
            raise ValueError(
                f"Unsupported video format '{ext or '(none)'}'. "
                f"Allowed: {', '.join(sorted(svc.ALLOWED_VIDEO_EXTS))}"
            )
        target = dest_dir / f"{prefix}-{idx}{ext}"
        file_bytes = 0
        with target.open("wb") as out_f:
            while True:
                chunk = await item.read(CHUNK_BYTES)
                if not chunk:
                    break
                file_bytes += len(chunk)
                total_bytes += len(chunk)
                if file_bytes > svc.MAX_FILE_BYTES:
                    raise ValueError(f"File '{orig_name}' exceeds the 150 MB limit.")
                if total_bytes > svc.MAX_TOTAL_BYTES:
                    raise ValueError("Total upload size exceeds the 300 MB limit.")
                out_f.write(chunk)
        if file_bytes == 0:
            raise ValueError(f"Uploaded file '{orig_name}' is empty.")
        saved.append((target, orig_name))
    return saved


@router.post("/analyse")
async def analyse_reference_videos(
    profile_name: str = Form(""),
    references: list[UploadFile] = File(...),
):
    tmp_dir = svc.STYLE_ROOT / f".tmp-ref-{uuid.uuid4().hex[:8]}"
    try:
        saved = await _stream_save_videos(references, tmp_dir, max_files=svc.MAX_REF_FILES, prefix="ref")
        return svc.analyse_references(saved, profile_name=profile_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Reference analysis failed: {exc}") from exc
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


@router.get("/profiles")
def list_style_profiles():
    return {"profiles": svc.list_profiles()}


@router.get("/profiles/{profile_id}")
def get_style_profile(profile_id: str):
    try:
        profile = svc.get_profile(profile_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not profile:
        raise HTTPException(status_code=404, detail="Style profile not found.")
    return profile


@router.patch("/profiles/{profile_id}")
def patch_style_profile(profile_id: str, payload: ProfileUpdateRequest):
    try:
        updated = svc.update_profile(profile_id, payload.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="Style profile not found.")
    return updated


@router.delete("/profiles/{profile_id}")
def remove_style_profile(profile_id: str):
    try:
        deleted = svc.delete_profile(profile_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Style profile not found.")
    return {"deleted": True, "profile_id": profile_id}


@router.get("/profiles/{profile_id}/previews/{filename}")
def serve_profile_preview(profile_id: str, filename: str):
    try:
        target = svc.get_preview_image(profile_id, filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not target:
        raise HTTPException(status_code=404, detail="Preview image not found.")
    return FileResponse(path=target, media_type="image/jpeg")


@router.post("/edits/plan")
async def create_style_edit_plan(
    profile_id: str = Form(...),
    raw_clips: list[UploadFile] = File(...),
):
    edit_id, edit_dir = svc.allocate_edit_dir()
    raw_dir = edit_dir / "raw"
    try:
        saved = await _stream_save_videos(raw_clips, raw_dir, max_files=svc.MAX_RAW_FILES, prefix="clip")
        clips_meta = []
        for path, orig_name in saved:
            meta = svc.probe_video(path)
            clips_meta.append({
                "filename": path.name,
                "original_name": orig_name,
                "meta": meta,
            })
        return svc.create_edit_plan(edit_id=edit_id, profile_id=profile_id, raw_clips=clips_meta)
    except ValueError as exc:
        shutil.rmtree(edit_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        shutil.rmtree(edit_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"Could not create edit plan: {exc}") from exc


@router.post("/edits/{edit_id}/render", status_code=202)
def render_style_edit(edit_id: str, payload: EditRenderRequest):
    try:
        return svc.queue_edit_render(
            edit_id,
            segments=payload.segments,
            aspect_ratio=payload.aspect_ratio,
            resolution=payload.resolution,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/edits")
def list_style_edits(limit: int = 20):
    bounded = max(1, min(100, limit))
    return {"edits": svc.list_edit_jobs(limit=bounded)}


@router.get("/edits/{edit_id}")
def get_style_edit(edit_id: str):
    try:
        job = svc.get_edit_job(edit_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not job:
        raise HTTPException(status_code=404, detail="Edit job not found.")
    return job


@router.get("/edits/{edit_id}/preview")
def preview_style_edit(edit_id: str):
    try:
        out = svc.get_edit_output_file(edit_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not out:
        raise HTTPException(status_code=404, detail="Rendered edit not available.")
    return FileResponse(path=out, media_type="video/mp4")


@router.get("/edits/{edit_id}/download")
def download_style_edit(edit_id: str):
    try:
        out = svc.get_edit_output_file(edit_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not out:
        raise HTTPException(status_code=404, detail="Rendered edit not available.")
    return FileResponse(path=out, media_type="video/mp4", filename=f"framelab-{edit_id}.mp4")
