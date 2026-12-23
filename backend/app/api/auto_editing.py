"""FastAPI routes for Phase 4: AI-Powered Automatic Video Editing."""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.services import auto_editing as svc
from app.services import multitrack_editor as mt

router = APIRouter(prefix="/api/auto-edit", tags=["AI Automatic Editing"])

CHUNK_BYTES = 1024 * 1024


async def _save_temp(upload: UploadFile, tmp_dir: Path, allowed: set[str], prefix: str) -> tuple[Path, str]:
    orig_name = Path(upload.filename or "").name
    ext = Path(orig_name).suffix.lower()
    if ext not in allowed:
        raise ValueError(f"Unsupported format '{ext or '(none)'}'. Allowed: {', '.join(sorted(allowed))}")
    tmp_dir.mkdir(parents=True, exist_ok=True)
    dest = tmp_dir / f"{prefix}-{uuid.uuid4().hex[:8]}{ext}"
    size = 0
    with dest.open("wb") as out_f:
        while True:
            chunk = await upload.read(CHUNK_BYTES)
            if not chunk:
                break
            size += len(chunk)
            if size > mt.MAX_ASSET_BYTES:
                raise ValueError(f"File '{orig_name}' exceeds 150 MB limit.")
            out_f.write(chunk)
    if size == 0:
        raise ValueError(f"File '{orig_name}' is empty.")
    return dest, orig_name


@router.get("/options")
def get_auto_edit_options():
    return svc.get_options()


@router.post("/jobs", status_code=202)
async def create_auto_edit_job(
    instruction: str = Form("Create an engaging highlight reel"),
    edit_mode: str = Form("duration"),
    target_duration: float | None = Form(None, ge=3, le=600),
    source_start: float | None = Form(None, ge=0),
    source_end: float | None = Form(None, gt=0),
    aspect_ratio: str = Form("16:9"),
    resolution: str = Form("720p"),
    include_title: bool = Form(True),
    raw_videos: list[UploadFile] = File(...),
    music_file: UploadFile | None = File(default=None),
):
    tmp_dir = mt.PROJECTS_ROOT / f".tmp-auto-{uuid.uuid4().hex[:8]}"
    try:
        non_empty = [f for f in raw_videos if f.filename]
        if not non_empty:
            raise ValueError("Upload at least 1 raw video file.")
        saved_videos = [await _save_temp(f, tmp_dir, svc.VIDEO_EXTS, f"vid{i}") for i, f in enumerate(non_empty, start=1)]
        saved_music = None
        if music_file and music_file.filename:
            saved_music = await _save_temp(music_file, tmp_dir, svc.AUDIO_EXTS, "music")

        return svc.create_auto_edit(
            instruction=instruction,
            edit_mode=edit_mode,
            target_duration=target_duration,
            source_start=source_start,
            source_end=source_end,
            aspect_ratio=aspect_ratio,
            resolution=resolution,
            include_title=include_title,
            video_uploads=saved_videos,
            music_upload=saved_music,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Auto-edit failed: {exc}") from exc
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


@router.get("/jobs/{project_id}")
def get_auto_edit_job(project_id: str):
    try:
        data = svc.get_auto_edit_status(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not data:
        raise HTTPException(status_code=404, detail="Auto-edit job not found.")
    return data

