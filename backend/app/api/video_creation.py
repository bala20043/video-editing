"""FastAPI routes for the FrameLab AI Video Creation module."""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.services import video_creation as svc

router = APIRouter(prefix="/api/video-creation", tags=["AI Video Creation"])

UPLOAD_CHUNK_BYTES = 1024 * 1024  # 1 MB streaming chunks


class DraftScriptRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=200)
    language: str = Field("en")
    target_duration_sec: int = Field(30, ge=15, le=600)


@router.get("/options")
def get_video_creation_options():
    return svc.get_options()


@router.post("/draft-script")
def draft_script(payload: DraftScriptRequest):
    try:
        return svc.draft_script_from_topic(
            topic=payload.topic,
            language=payload.language,
            target_duration_sec=payload.target_duration_sec,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/jobs")
def list_video_creation_jobs(limit: int = 20):
    bounded = max(1, min(100, limit))
    return {"jobs": svc.list_jobs(limit=bounded)}


@router.post("/jobs", status_code=202)
async def create_video_creation_job(
    topic: str = Form(...),
    script: str = Form(...),
    aspect_ratio: str = Form("16:9"),
    language: str = Form("en"),
    voice: str = Form("en-US-AriaNeural"),
    template: str = Form("glass"),
    include_music: bool = Form(True),
    include_text_overlays: bool = Form(True),
    target_duration_sec: int = Form(30, ge=15, le=600),
    media: list[UploadFile] = File(default=[]),
):
    non_empty_media = [m for m in media if m.filename]
    if len(non_empty_media) > svc.MAX_MEDIA_FILES:
        raise HTTPException(
            status_code=400,
            detail=f"A maximum of {svc.MAX_MEDIA_FILES} media files is allowed per job.",
        )

    job_id, job_dir = svc.allocate_job_id()
    media_dir = job_dir / "media"
    saved_media: list[dict[str, str]] = []
    total_bytes = 0

    try:
        if non_empty_media:
            media_dir.mkdir(parents=True, exist_ok=True)
            for idx, item in enumerate(non_empty_media, start=1):
                orig_name = Path(item.filename or "").name
                ext = Path(orig_name).suffix.lower()
                if ext not in svc.ALLOWED_MEDIA_EXTS:
                    raise ValueError(
                        f"Unsupported media file type '{ext or '(none)'}'. "
                        f"Allowed: {', '.join(sorted(svc.ALLOWED_MEDIA_EXTS))}"
                    )
                safe_name = f"media-{idx}{ext}"
                dest = media_dir / safe_name
                file_bytes = 0
                with dest.open("wb") as out_f:
                    while True:
                        chunk = await item.read(UPLOAD_CHUNK_BYTES)
                        if not chunk:
                            break
                        file_bytes += len(chunk)
                        total_bytes += len(chunk)
                        if file_bytes > svc.MAX_MEDIA_BYTES:
                            raise ValueError(
                                f"Media file '{orig_name}' exceeds the 100 MB per-file limit."
                            )
                        if total_bytes > svc.MAX_TOTAL_MEDIA_BYTES:
                            raise ValueError(
                                "Total uploaded media exceeds the 150 MB per-job limit."
                            )
                        out_f.write(chunk)
                if file_bytes == 0:
                    dest.unlink(missing_ok=True)
                    raise ValueError(f"Uploaded file '{orig_name}' is empty.")

                saved_media.append({
                    "filename": safe_name,
                    "original_name": orig_name,
                    "kind": "image" if ext in svc.ALLOWED_IMAGE_EXTS else "video",
                    "size_bytes": str(file_bytes),
                })

        job = svc.create_job(
            topic=topic,
            script=script,
            aspect_ratio=aspect_ratio,
            language=language,
            voice=voice,
            template=template,
            include_music=include_music,
            include_text_overlays=include_text_overlays,
            target_duration_sec=target_duration_sec,
            media_files=saved_media,
            job_id=job_id,
        )
        return job
    except ValueError as exc:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise


@router.get("/jobs/{job_id}")
def get_video_creation_job(job_id: str):
    try:
        job = svc.get_job(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@router.get("/jobs/{job_id}/preview")
def preview_video_creation_job(job_id: str):
    try:
        out_file = svc.get_output_file(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not out_file:
        raise HTTPException(status_code=404, detail="Rendered video not available.")
    return FileResponse(path=out_file, media_type="video/mp4")


@router.get("/jobs/{job_id}/download")
def download_video_creation_job(job_id: str):
    try:
        out_file = svc.get_output_file(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not out_file:
        raise HTTPException(status_code=404, detail="Rendered video not available.")
    return FileResponse(
        path=out_file,
        media_type="video/mp4",
        filename=f"framelab-{job_id}.mp4",
    )
