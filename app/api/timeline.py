"""Professional Multitrack Timeline, EDL & Persistent Undo/Redo API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.engines.timeline.edit_operations import HistoryBoundaryError, TimelineConflictError
from app.engines.timeline.models import (
    ClipCreateRequest,
    ClipSplitRequest,
    ClipUpdateRequest,
    GenerateFromPlanRequest,
    Timeline,
    TimelineHistoryResponse,
    TimelineReplaceRequest,
    Track,
    TrackCreateRequest,
    TrackUpdateRequest,
)
from app.engines.timeline.timeline_manager import (
    create_clip_op,
    create_track_op,
    delete_clip_op,
    delete_track_op,
    generate_from_plan_op,
    get_timeline,
    get_timeline_history,
    redo_timeline,
    replace_timeline,
    split_clip_op,
    undo_timeline,
    update_clip_op,
    update_track_op,
)

router = APIRouter(prefix="/api/v1/timeline", tags=["Professional Timeline"])


def _handle_err(exc: Exception) -> HTTPException:
    if isinstance(exc, TimelineConflictError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, HistoryBoundaryError):
        return HTTPException(status_code=409, detail=str(exc))
    msg = str(exc)
    if "not found" in msg.lower():
        return HTTPException(status_code=404, detail=msg)
    return HTTPException(status_code=400, detail=msg)


@router.get("/{project_id}", response_model=Timeline)
def read_timeline(project_id: str):
    try:
        return get_timeline(project_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.put("/{project_id}", response_model=Timeline)
def put_timeline(project_id: str, body: TimelineReplaceRequest):
    try:
        return replace_timeline(
            project_id=project_id,
            tracks=body.tracks,
            clips=body.clips,
            edl_entries=body.edl_entries,
            expected_version=body.expected_version,
            operation=body.operation_label,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/{project_id}/tracks", response_model=dict[str, list[Track]])
def list_tracks(project_id: str):
    try:
        tl = get_timeline(project_id)
        return {"tracks": tl.tracks}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/{project_id}/tracks", status_code=201)
def add_track_endpoint(project_id: str, body: TrackCreateRequest):
    try:
        tl, track = create_track_op(project_id, body)
        return {"track": track, "timeline": tl}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.patch("/{project_id}/tracks/{track_id}")
def patch_track_endpoint(project_id: str, track_id: str, body: TrackUpdateRequest):
    try:
        tl, track = update_track_op(project_id, track_id, body)
        return {"track": track, "timeline": tl}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.delete("/{project_id}/tracks/{track_id}", response_model=Timeline)
def delete_track_endpoint(project_id: str, track_id: str):
    try:
        return delete_track_op(project_id, track_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/{project_id}/clips", status_code=201)
def add_clip_endpoint(project_id: str, body: ClipCreateRequest):
    try:
        tl, clip = create_clip_op(project_id, body)
        return {"clip": clip, "timeline": tl}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.patch("/{project_id}/clips/{clip_id}")
def patch_clip_endpoint(project_id: str, clip_id: str, body: ClipUpdateRequest):
    try:
        tl, clip = update_clip_op(project_id, clip_id, body)
        return {"clip": clip, "timeline": tl}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.delete("/{project_id}/clips/{clip_id}", response_model=Timeline)
def delete_clip_endpoint(project_id: str, clip_id: str, expected_version: int | None = None):
    try:
        return delete_clip_op(project_id, clip_id, expected_version=expected_version)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/{project_id}/clips/{clip_id}/split")
def split_clip_endpoint(project_id: str, clip_id: str, body: ClipSplitRequest):
    try:
        tl, left_clip, right_clip = split_clip_op(project_id, clip_id, body)
        return {"left_clip": left_clip, "right_clip": right_clip, "timeline": tl}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/{project_id}/undo", response_model=Timeline)
def undo_endpoint(project_id: str):
    try:
        return undo_timeline(project_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/{project_id}/redo", response_model=Timeline)
def redo_endpoint(project_id: str):
    try:
        return redo_timeline(project_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/{project_id}/history", response_model=TimelineHistoryResponse)
def history_endpoint(project_id: str):
    try:
        return get_timeline_history(project_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/{project_id}/generate-from-plan", response_model=Timeline)
def generate_from_plan_endpoint(project_id: str, body: GenerateFromPlanRequest):
    try:
        return generate_from_plan_op(
            project_id=project_id,
            plan_id=body.plan_id,
            clear_existing_clips=body.clear_existing_clips,
            expected_version=body.expected_version,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc

