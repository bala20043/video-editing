"""Strict validation for tracks, clips, source ranges, overlaps, speeds & media references."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from app.engines.timeline.models import (
    MAX_PLAYBACK_SPEED,
    MIN_PLAYBACK_SPEED,
    TimelineClip,
    Track,
)


def expected_duration_ms(source_in_ms: int, source_out_ms: int, playback_speed: float) -> int:
    span = source_out_ms - source_in_ms
    if span <= 0:
        raise ValueError("source_out_ms must be greater than source_in_ms.")
    return max(1, int(round(span / playback_speed)))


def validate_playback_speed(speed: float) -> None:
    if not (MIN_PLAYBACK_SPEED <= speed <= MAX_PLAYBACK_SPEED):
        raise ValueError(
            f"Unsupported playback speed {speed}. Must be between {MIN_PLAYBACK_SPEED} and {MAX_PLAYBACK_SPEED}."
        )


def validate_track_exists(tracks: list[Track], track_id: str) -> Track:
    for t in tracks:
        if t.id == track_id:
            return t
    raise ValueError(f"Track '{track_id}' does not exist in this timeline.")


def validate_track_unlocked(track: Track) -> None:
    if track.locked:
        raise ValueError(f"Track '{track.name}' ({track.id}) is locked and cannot be modified.")


def validate_clip_media_reference(
    conn: sqlite3.Connection,
    project_id: str,
    clip: TimelineClip,
    check_source_bounds: bool = True,
) -> dict[str, Any]:
    """Ensure the referenced media_asset exists in this project and source bounds fit."""
    row = conn.execute(
        "SELECT id, role, metadata_json, original_filename FROM media_assets WHERE id = ? AND project_id = ?",
        (clip.media_asset_id, project_id),
    ).fetchone()
    if not row:
        raise ValueError(
            f"Media asset '{clip.media_asset_id}' not found in project '{project_id}'."
        )
    meta = json.loads(row["metadata_json"] or "{}")
    if check_source_bounds and row["role"] in ("raw", "reference", "audio"):
        dur_sec = meta.get("duration")
        if dur_sec is not None and float(dur_sec) > 0:
            max_ms = int(round(float(dur_sec) * 1000))
            # Allow tiny container rounding slack (100ms)
            if clip.source_out_ms > max_ms + 100:
                raise ValueError(
                    f"Clip source_out_ms ({clip.source_out_ms}) exceeds asset duration ({max_ms} ms) for '{row['original_filename']}'."
                )
    return dict(row)


def validate_clip_basics(clip: TimelineClip) -> None:
    if clip.timeline_start_ms < 0:
        raise ValueError("timeline_start_ms cannot be negative.")
    if clip.source_in_ms < 0:
        raise ValueError("source_in_ms cannot be negative.")
    if clip.source_out_ms <= clip.source_in_ms:
        raise ValueError("source_out_ms must be greater than source_in_ms.")
    if clip.duration_ms <= 0:
        raise ValueError("duration_ms must be greater than zero.")
    validate_playback_speed(clip.playback_speed)


def validate_no_disallowed_overlaps(tracks: list[Track], clips: list[TimelineClip]) -> None:
    """Enforce non-overlapping clips only on tracks where `allow_overlap` is False."""
    by_track: dict[str, list[TimelineClip]] = {}
    for c in clips:
        by_track.setdefault(c.track_id, []).append(c)

    track_map = {t.id: t for t in tracks}
    for tid, t_clips in by_track.items():
        track = track_map.get(tid)
        if not track:
            raise ValueError(f"Clip references missing track '{tid}'.")
        if track.allow_overlap:
            continue
        sorted_clips = sorted(t_clips, key=lambda x: (x.timeline_start_ms, x.duration_ms))
        for i in range(len(sorted_clips) - 1):
            a = sorted_clips[i]
            b = sorted_clips[i + 1]
            if a.timeline_end_ms > b.timeline_start_ms:
                raise ValueError(
                    f"Overlapping clips on non-overlap track '{track.name}' ({tid}): "
                    f"'{a.id}' [{a.timeline_start_ms}-{a.timeline_end_ms} ms] overlaps "
                    f"'{b.id}' [{b.timeline_start_ms}-{b.timeline_end_ms} ms]."
                )


def validate_timeline_full(
    conn: sqlite3.Connection,
    project_id: str,
    tracks: list[Track],
    clips: list[TimelineClip],
    check_media: bool = True,
) -> None:
    track_ids = [t.id for t in tracks]
    if len(track_ids) != len(set(track_ids)):
        raise ValueError("Duplicate track IDs are not allowed.")
    clip_ids = [c.id for c in clips]
    if len(clip_ids) != len(set(clip_ids)):
        raise ValueError("Duplicate clip IDs are not allowed.")

    for c in clips:
        validate_track_exists(tracks, c.track_id)
        validate_clip_basics(c)
        if check_media:
            validate_clip_media_reference(conn, project_id, c)

    validate_no_disallowed_overlaps(tracks, clips)

