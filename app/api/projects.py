"""Projects, Home Screen summary, Timeline, Edit Plan & AI Agent conversation APIs."""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException

from app.db.database import default_edit_plan, default_timeline, get_conn, utc_now
from app.queue import worker
from app.schemas.models import (
    AssistantInstructionRequest,
    AssistantMessageResponse,
    HomeScreenResponse,
    ProjectCreateRequest,
    ProjectResponse,
    TimelineSaveRequest,
    TimelineSummary,
)
from app.services.storage import create_project_dirs
from app.utils.files import validate_uuid

router = APIRouter(prefix="/api/v1/projects", tags=["Projects & Workspace"])


def _row_to_project(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "aspect_ratio": row["aspect_ratio"],
        "resolution": row["resolution"],
        "fps": row["fps"],
        "status": row["status"],
        "selected_video_asset_id": row["selected_video_asset_id"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _row_to_asset(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "role": row["role"],
        "original_filename": row["original_filename"],
        "mime_type": row["mime_type"],
        "file_size": row["file_size"],
        "metadata": json.loads(row["metadata_json"] or "{}"),
        "stream_url": f"/api/v1/projects/{row['project_id']}/media/{row['id']}/stream",
        "created_at": row["created_at"],
    }


def _row_to_msg(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "role": row["role"],
        "content": row["content"],
        "metadata": json.loads(row["metadata_json"] or "{}"),
        "created_at": row["created_at"],
    }


def _require_project(conn: Any, project_id: str) -> Any:
    try:
        pid = validate_uuid(project_id, "project_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    row = conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Project not found.")
    return row


@router.get("", response_model=dict[str, list[ProjectResponse]])
def list_projects(limit: int = 50):
    bounded = max(1, min(200, limit))
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC LIMIT ?", (bounded,)).fetchall()
    return {"projects": [_row_to_project(r) for r in rows]}


@router.post("", response_model=ProjectResponse, status_code=201)
def create_project(payload: ProjectCreateRequest):
    pid = str(uuid.uuid4())
    now = utc_now()
    create_project_dirs(pid)
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO projects (id, name, description, aspect_ratio, resolution, fps, status, timeline_json, edit_plan_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 'draft', ?, ?, ?, ?)
            """,
            (
                pid,
                payload.name.strip(),
                payload.description.strip(),
                payload.aspect_ratio,
                payload.resolution,
                payload.fps,
                json.dumps(default_timeline()),
                json.dumps(default_edit_plan()),
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
    return _row_to_project(row)


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(project_id: str):
    with get_conn() as conn:
        row = _require_project(conn, project_id)
    return _row_to_project(row)


@router.get("/{project_id}/home", response_model=HomeScreenResponse)
def get_home_screen(project_id: str):
    with get_conn() as conn:
        row = _require_project(conn, project_id)
        pid = row["id"]
        sel_asset = None
        if row["selected_video_asset_id"]:
            ar = conn.execute("SELECT * FROM media_assets WHERE id = ? AND project_id = ?", (row["selected_video_asset_id"], pid)).fetchone()
            if ar:
                sel_asset = _row_to_asset(ar)
        tl = json.loads(row["timeline_json"] or "{}")
        clips = tl.get("clips") or []
        dur = max((float(c.get("timeline_start", 0)) + float(c.get("duration", 0)) for c in clips), default=0.0)
        msg_rows = conn.execute("SELECT * FROM assistant_messages WHERE project_id = ? ORDER BY created_at ASC LIMIT 50", (pid,)).fetchall()
        prof_cnt = conn.execute("SELECT COUNT(*) FROM reference_profiles WHERE project_id = ?", (pid,)).fetchone()[0]
    return {
        "project": _row_to_project(row),
        "selected_video": sel_asset,
        "timeline_summary": TimelineSummary(track_count=len(tl.get("tracks") or []), clip_count=len(clips), duration_sec=round(dur, 3)),
        "assistant_messages": [_row_to_msg(m) for m in msg_rows],
        "recent_jobs": worker.list_jobs(project_id=pid, limit=10),
        "reference_status": "analysed" if prof_cnt > 0 else "not_analysed",
        "qa_status": "not_run",
    }


@router.get("/{project_id}/timeline")
def get_timeline(project_id: str):
    with get_conn() as conn:
        row = _require_project(conn, project_id)
    return json.loads(row["timeline_json"] or "{}")


@router.put("/{project_id}/timeline")
def save_timeline(project_id: str, body: TimelineSaveRequest):
    tl = {"schema_version": 1, "tracks": body.tracks, "clips": body.clips}
    now = utc_now()
    with get_conn() as conn:
        row = _require_project(conn, project_id)
        conn.execute("UPDATE projects SET timeline_json = ?, updated_at = ? WHERE id = ?", (json.dumps(tl), now, row["id"]))
    return tl


@router.post("/{project_id}/timeline/undo")
def timeline_undo_contract(project_id: str):
    from app.engines.timeline.edit_operations import HistoryBoundaryError
    from app.engines.timeline.timeline_manager import undo_timeline

    with get_conn() as conn:
        _require_project(conn, project_id)
    try:
        return undo_timeline(project_id)
    except HistoryBoundaryError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{project_id}/timeline/redo")
def timeline_redo_contract(project_id: str):
    from app.engines.timeline.edit_operations import HistoryBoundaryError
    from app.engines.timeline.timeline_manager import redo_timeline

    with get_conn() as conn:
        _require_project(conn, project_id)
    try:
        return redo_timeline(project_id)
    except HistoryBoundaryError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/{project_id}/edit-plan")
def get_edit_plan(project_id: str):
    with get_conn() as conn:
        row = _require_project(conn, project_id)
    return json.loads(row["edit_plan_json"] or "{}")


@router.get("/{project_id}/assistant/messages", response_model=dict[str, list[AssistantMessageResponse]])
def list_assistant_messages(project_id: str):
    with get_conn() as conn:
        row = _require_project(conn, project_id)
        rows = conn.execute(
            "SELECT * FROM assistant_messages WHERE project_id = ? ORDER BY created_at ASC",
            (row["id"],),
        ).fetchall()
    return {"messages": [_row_to_msg(r) for r in rows]}


@router.post("/{project_id}/assistant/messages", status_code=202)
def send_assistant_instruction(project_id: str, body: AssistantInstructionRequest):
    now = utc_now()
    user_msg_id = str(uuid.uuid4())
    reply_msg_id = str(uuid.uuid4())
    with get_conn() as conn:
        row = _require_project(conn, project_id)
        pid = row["id"]
        conn.execute(
            "INSERT INTO assistant_messages (id, project_id, role, content, metadata_json, created_at) VALUES (?, ?, 'user', ?, '{}', ?)",
            (user_msg_id, pid, body.instruction.strip(), now),
        )
    job = worker.enqueue_job(pid, "assistant_instruction", {"instruction": body.instruction.strip()})
    placeholder_reply = (
        "Instruction recorded and queued as a Phase 2 placeholder job. "
        "Actual AI editing decision planning arrives in Phase 4."
    )
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO assistant_messages (id, project_id, role, content, metadata_json, created_at) VALUES (?, ?, 'assistant', ?, ?, ?)",
            (reply_msg_id, pid, placeholder_reply, json.dumps({"job_id": job["id"], "placeholder": True}), utc_now()),
        )
    return {"user_message_id": user_msg_id, "assistant_message_id": reply_msg_id, "job": job}

