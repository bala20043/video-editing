"""Job polling, events, cancellation & Server-Sent Events (SSE) endpoints."""

from __future__ import annotations

import asyncio
import json
from typing import AsyncIterator

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.queue import worker
from app.schemas.models import JobEventResponse, JobResponse
from app.utils.files import validate_uuid

router = APIRouter(prefix="/api/v1/jobs", tags=["Jobs & Events"])


@router.get("", response_model=dict[str, list[JobResponse]])
def list_all_jobs(project_id: str | None = None, limit: int = 50):
    pid = None
    if project_id:
        try:
            pid = validate_uuid(project_id, "project_id")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"jobs": worker.list_jobs(project_id=pid, limit=limit)}


@router.get("/{job_id}", response_model=JobResponse)
def get_job_status(job_id: str):
    try:
        jid = validate_uuid(job_id, "job_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    job = worker.get_job(jid)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@router.get("/{job_id}/events", response_model=dict[str, list[JobEventResponse]])
def list_job_events(job_id: str, after_id: int = 0):
    try:
        jid = validate_uuid(job_id, "job_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not worker.get_job(jid):
        raise HTTPException(status_code=404, detail="Job not found.")
    return {"events": worker.get_job_events(jid, after_id=after_id)}


@router.post("/{job_id}/cancel", response_model=JobResponse)
def cancel_job_endpoint(job_id: str):
    try:
        jid = validate_uuid(job_id, "job_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    job = worker.cancel_job(jid)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@router.get("/{job_id}/stream")
async def stream_job_events(job_id: str):
    """Server-Sent Events stream for real-time job progress and tool execution events."""
    try:
        jid = validate_uuid(job_id, "job_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not worker.get_job(jid):
        raise HTTPException(status_code=404, detail="Job not found.")

    async def _event_gen() -> AsyncIterator[str]:
        last_id = 0
        for _ in range(120):
            events = worker.get_job_events(jid, after_id=last_id)
            for ev in events:
                last_id = ev["id"]
                yield f"event: {ev['event_type']}\ndata: {json.dumps(ev)}\n\n"
            job = worker.get_job(jid)
            if job and job["status"] in {"completed", "failed", "cancelled"}:
                yield f"event: done\ndata: {json.dumps(job)}\n\n"
                return
            await asyncio.sleep(0.25)

    return StreamingResponse(_event_gen(), media_type="text/event-stream")

