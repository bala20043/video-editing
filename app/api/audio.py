"""Phase 10 Professional Audio Design, Waveforms, Automation & Ducking API (`/api/v1/audio`)."""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException

from app.api.projects import _require_project
from app.db.database import get_conn
from app.engines.audio.automation import normalize_keyframes
from app.engines.audio.ducking import get_ducking_settings, save_ducking_settings
from app.engines.audio.models import (
    ClipAutomationUpdateRequest,
    DuckingSettings,
    DuckingUpdateRequest,
    WaveformResponse,
)
from app.engines.audio.waveform import generate_waveform
from app.engines.timeline.models import ClipUpdateRequest
from app.engines.timeline.timeline_manager import get_timeline, update_clip_op
from app.services.storage import resolve_stored_media
from app.utils.files import validate_uuid

router = APIRouter(prefix="/api/v1/audio", tags=["Audio Design & SFX"])


@router.get("/{project_id}/assets/{asset_id}/waveform", response_model=WaveformResponse)
def get_asset_waveform(project_id: str, asset_id: str, bins: int = 120):
    try:
        aid = validate_uuid(asset_id, "asset_id")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    with get_conn() as conn:
        proj = _require_project(conn, project_id)
        row = conn.execute(
            "SELECT id, storage_path, metadata_json FROM media_assets WHERE id = ? AND project_id = ?",
            (aid, proj["id"]),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Audio/media asset not found in project.")

    meta = json.loads(row["metadata_json"] or "{}")
    path = resolve_stored_media(row["storage_path"])
    try:
        return generate_waveform(aid, path, duration_sec=meta.get("duration"), bins=bins)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{project_id}/ducking", response_model=DuckingSettings)
def read_ducking_settings(project_id: str):
    try:
        return get_ducking_settings(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/{project_id}/ducking", response_model=DuckingSettings)
def update_ducking_settings(project_id: str, body: DuckingUpdateRequest):
    try:
        return save_ducking_settings(project_id, body)
    except ValueError as exc:
        msg = str(exc)
        raise HTTPException(status_code=404 if "not found" in msg.lower() else 400, detail=msg) from exc


@router.patch("/{project_id}/clips/{clip_id}/automation")
def update_clip_automation(project_id: str, clip_id: str, body: ClipAutomationUpdateRequest):
    try:
        tl = get_timeline(project_id)
        clip = next((c for c in tl.clips if c.id == clip_id), None)
        if not clip:
            raise HTTPException(status_code=404, detail=f"Clip '{clip_id}' not found on timeline.")

        effects = dict(clip.effects)
        if body.volume is not None:
            effects["volume"] = body.volume
        if body.audio_fade_in_ms is not None:
            effects["audio_fade_in_ms"] = body.audio_fade_in_ms
        if body.audio_fade_out_ms is not None:
            effects["audio_fade_out_ms"] = body.audio_fade_out_ms
        if body.volume_keyframes is not None:
            kfs = normalize_keyframes(body.volume_keyframes)
            effects["volume_keyframes"] = [k.model_dump() for k in kfs]

        updated_tl, updated_clip = update_clip_op(
            project_id, clip_id, ClipUpdateRequest(effects=effects)
        )
        return {"clip": updated_clip, "timeline": updated_tl}
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

