"""Track creation, updates, reordering & safe removal."""

from __future__ import annotations

import uuid

from app.engines.timeline.models import TimelineClip, Track, TrackCreateRequest, TrackUpdateRequest
from app.engines.timeline.validation import validate_track_exists


def default_tracks() -> list[Track]:
    return [
        Track(id="V1", name="Main Video", track_type="video", order_index=0, allow_overlap=False),
        Track(id="V2", name="Overlay / B-Roll", track_type="video", order_index=1, allow_overlap=True),
        Track(id="A1", name="Dialogue / Speech", track_type="audio", order_index=2, allow_overlap=True),
        Track(id="A2", name="Music", track_type="audio", order_index=3, allow_overlap=True),
        Track(id="T1", name="Captions", track_type="text", order_index=4, allow_overlap=False),
    ]


def _normalize_order(tracks: list[Track]) -> list[Track]:
    return [t.model_copy(update={"order_index": idx}) for idx, t in enumerate(tracks)]


def add_track(tracks: list[Track], req: TrackCreateRequest) -> tuple[list[Track], Track]:
    prefix = {"video": "V", "audio": "A", "text": "T"}[req.track_type]
    tid = f"{prefix}-{uuid.uuid4().hex[:6].upper()}"
    insert_idx = req.order_index if req.order_index is not None else len(tracks)
    new_track = Track(
        id=tid,
        name=req.name.strip(),
        track_type=req.track_type,
        order_index=insert_idx,
        visible=req.visible,
        muted=req.muted,
        solo=req.solo,
        locked=req.locked,
        allow_overlap=req.allow_overlap,
    )
    updated = list(tracks)
    updated.insert(min(insert_idx, len(updated)), new_track)
    normalized = _normalize_order(updated)
    saved_track = next(t for t in normalized if t.id == tid)
    return normalized, saved_track


def update_track(tracks: list[Track], track_id: str, req: TrackUpdateRequest) -> tuple[list[Track], Track]:
    target = validate_track_exists(tracks, track_id)
    data = target.model_dump()
    for field in ("name", "visible", "muted", "solo", "locked", "allow_overlap", "gain", "category"):
        val = getattr(req, field)
        if val is not None:
            data[field] = val.strip() if isinstance(val, str) else val
    updated_target = Track.model_validate(data)

    remaining = [t for t in tracks if t.id != track_id]
    if req.order_index is not None:
        remaining.insert(min(req.order_index, len(remaining)), updated_target)
    else:
        remaining.insert(min(target.order_index, len(remaining)), updated_target)
    normalized = _normalize_order(remaining)
    saved_track = next(t for t in normalized if t.id == track_id)
    return normalized, saved_track


def remove_track(tracks: list[Track], clips: list[TimelineClip], track_id: str) -> tuple[list[Track], list[TimelineClip]]:
    target = validate_track_exists(tracks, track_id)
    if target.locked:
        raise ValueError(f"Track '{target.name}' ({track_id}) is locked and cannot be removed.")
    remaining_tracks = _normalize_order([t for t in tracks if t.id != track_id])
    remaining_clips = [c for c in clips if c.track_id != track_id]
    return remaining_tracks, remaining_clips

