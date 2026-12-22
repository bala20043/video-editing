"""FastAPI routes for the FrameLab AI Video Creation module."""

from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.services import video_creation as svc

router = APIRouter(prefix="/api/video-creation", tags=["AI Video Creation"])


@router.get("/options")
def get_video_creation_options():
    return svc.get_options()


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
    media: list[UploadFile] = File(default=[]),
):
    uploaded: list[tuple[str, bytes]] = []
    for item in media:
        if not item.filename:
            continue
        data = await item.read()
        if data:
            uploaded.append((item.filename, data))

    try:
        job = svc.create_job(
            topic=topic,
            script=script,
            aspect_ratio=aspect_ratio,
            language=language,
            voice=voice,
            template=template,
            include_music=include_music,
            include_text_overlays=include_text_overlays,
            uploaded_media=uploaded,
        )
        return job
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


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

