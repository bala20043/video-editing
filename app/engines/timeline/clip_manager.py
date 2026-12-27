"""Validated multitrack clip operations (add, move, trim, speed, split, remove)."""

from __future__ import annotations

import uuid

from app.engines.timeline.models import (
    ClipCreateRequest,
    ClipSplitRequest,
    ClipType,
    ClipUpdateRequest,
    TimelineClip,
    Track,
)
from app.engines.timeline.validation import (
    expected_duration_ms,
    validate_clip_basics,
    validate_no_disallowed_overlaps,
    validate_playback_speed,
    validate_track_exists,
    validate_track_unlocked,
)


def _infer_clip_type(track: Track, asset_role: str) -> ClipType:
    if asset_role == "image":
        return "image"
    if asset_role == "audio" or track.track_type == "audio":
        return "audio"
    if track.track_type == "text":
        return "text"
    return "video"


def add_clip(
    tracks: list[Track],
    clips: list[TimelineClip],
    req: ClipCreateRequest,
    asset_role: str,
    asset_filename: str = "",
) -> tuple[list[TimelineClip], TimelineClip]:
    track = validate_track_exists(tracks, req.track_id)
    validate_track_unlocked(track)
    validate_playback_speed(req.playback_speed)

    dur_ms = req.duration_ms if req.duration_ms is not None else expected_duration_ms(
        req.source_in_ms, req.source_out_ms, req.playback_speed
    )
    clip = TimelineClip(
        id=str(uuid.uuid4()),
        track_id=req.track_id,
        media_asset_id=req.media_asset_id,
        clip_type=req.clip_type or _infer_clip_type(track, asset_role),
        source_in_ms=req.source_in_ms,
        source_out_ms=req.source_out_ms,
        timeline_start_ms=req.timeline_start_ms,
        duration_ms=dur_ms,
        playback_speed=req.playback_speed,
        label=req.label or asset_filename,
        effects=dict(req.effects),
        metadata=dict(req.metadata),
    )
    validate_clip_basics(clip)
    updated = [*clips, clip]
    validate_no_disallowed_overlaps(tracks, updated)
    return updated, clip


def update_clip(
    tracks: list[Track],
    clips: list[TimelineClip],
    clip_id: str,
    req: ClipUpdateRequest,
) -> tuple[list[TimelineClip], TimelineClip]:
    existing = next((c for c in clips if c.id == clip_id), None)
    if not existing:
        raise ValueError(f"Clip '{clip_id}' not found on timeline.")

    src_track = validate_track_exists(tracks, existing.track_id)
    validate_track_unlocked(src_track)

    new_track_id = req.track_id if req.track_id is not None else existing.track_id
    if new_track_id != existing.track_id:
        dst_track = validate_track_exists(tracks, new_track_id)
        validate_track_unlocked(dst_track)

    src_in = req.source_in_ms if req.source_in_ms is not None else existing.source_in_ms
    src_out = req.source_out_ms if req.source_out_ms is not None else existing.source_out_ms
    speed = req.playback_speed if req.playback_speed is not None else existing.playback_speed
    validate_playback_speed(speed)

    if req.duration_ms is not None:
        dur = req.duration_ms
    elif req.source_in_ms is not None or req.source_out_ms is not None or req.playback_speed is not None:
        dur = expected_duration_ms(src_in, src_out, speed)
    else:
        dur = existing.duration_ms

    updated_clip = TimelineClip(
        id=existing.id,
        track_id=new_track_id,
        media_asset_id=existing.media_asset_id,
        clip_type=existing.clip_type,
        source_in_ms=src_in,
        source_out_ms=src_out,
        timeline_start_ms=req.timeline_start_ms if req.timeline_start_ms is not None else existing.timeline_start_ms,
        duration_ms=dur,
        playback_speed=speed,
        label=req.label if req.label is not None else existing.label,
        effects=req.effects if req.effects is not None else dict(existing.effects),
        metadata=req.metadata if req.metadata is not None else dict(existing.metadata),
    )
    validate_clip_basics(updated_clip)

    new_clips = [updated_clip if c.id == clip_id else c for c in clips]
    validate_no_disallowed_overlaps(tracks, new_clips)
    return new_clips, updated_clip


def split_clip(
    tracks: list[Track],
    clips: list[TimelineClip],
    clip_id: str,
    req: ClipSplitRequest,
) -> tuple[list[TimelineClip], TimelineClip, TimelineClip]:
    """Split a clip at an absolute timeline timestamp (`split_at_ms`) using integer ms math."""
    existing = next((c for c in clips if c.id == clip_id), None)
    if not existing:
        raise ValueError(f"Clip '{clip_id}' not found on timeline.")

    track = validate_track_exists(tracks, existing.track_id)
    validate_track_unlocked(track)

    split_at = req.split_at_ms
    if split_at <= existing.timeline_start_ms or split_at >= existing.timeline_end_ms:
        raise ValueError(
            f"split_at_ms ({split_at}) must lie strictly inside clip bounds "
            f"({existing.timeline_start_ms}, {existing.timeline_end_ms})."
        )

    left_dur = split_at - existing.timeline_start_ms
    right_dur = existing.timeline_end_ms - split_at
    source_split = existing.source_in_ms + int(round(left_dur * existing.playback_speed))
    # Clamp strictly inside source bounds to guard rounding edges
    source_split = max(existing.source_in_ms + 1, min(existing.source_out_ms - 1, source_split))

    left_clip = existing.model_copy(
        update={"source_out_ms": source_split, "duration_ms": left_dur}
    )
    right_clip = TimelineClip(
        id=str(uuid.uuid4()),
        track_id=existing.track_id,
        media_asset_id=existing.media_asset_id,
        clip_type=existing.clip_type,
        source_in_ms=source_split,
        source_out_ms=existing.source_out_ms,
        timeline_start_ms=split_at,
        duration_ms=right_dur,
        playback_speed=existing.playback_speed,
        label=existing.label,
        effects=dict(existing.effects),
        metadata={**existing.metadata, "split_from_clip_id": existing.id},
    )
    validate_clip_basics(left_clip)
    validate_clip_basics(right_clip)

    new_clips: list[TimelineClip] = []
    for c in clips:
        if c.id == clip_id:
            new_clips.extend([left_clip, right_clip])
        else:
            new_clips.append(c)

    validate_no_disallowed_overlaps(tracks, new_clips)
    return new_clips, left_clip, right_clip


def remove_clip(
    tracks: list[Track],
    clips: list[TimelineClip],
    clip_id: str,
) -> list[TimelineClip]:
    existing = next((c for c in clips if c.id == clip_id), None)
    if not existing:
        raise ValueError(f"Clip '{clip_id}' not found on timeline.")
    track = validate_track_exists(tracks, existing.track_id)
    validate_track_unlocked(track)
    return [c for c in clips if c.id != clip_id]

