"""Resolve Phase 5 timeline clip media references safely via storage & FFprobe."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from app.engines.rendering.models import ResolvedClipMedia
from app.engines.timeline.models import Timeline
from app.services.storage import resolve_stored_media
from app.utils.files import probe_media


def resolve_timeline_media(
    conn: sqlite3.Connection,
    project_id: str,
    timeline: Timeline,
) -> dict[str, ResolvedClipMedia]:
    """Verify every referenced clip asset exists in SQLite and on disk, probed with FFprobe."""
    resolved: dict[str, ResolvedClipMedia] = {}
    asset_cache: dict[str, tuple[str, Path, dict]] = {}

    for clip in timeline.clips:
        aid = clip.media_asset_id
        if aid not in asset_cache:
            row = conn.execute(
                "SELECT id, role, storage_path, metadata_json, original_filename FROM media_assets WHERE id = ? AND project_id = ?",
                (aid, project_id),
            ).fetchone()
            if not row:
                raise ValueError(
                    f"Clip '{clip.id}' references missing media asset '{aid}' in project '{project_id}'."
                )
            path = resolve_stored_media(row["storage_path"])
            if not path.is_file():
                raise ValueError(
                    f"Source media file for asset '{row['original_filename']}' ({aid}) is missing on disk."
                )
            probe_role = row["role"]
            if probe_role not in ("raw", "reference", "audio", "image"):
                raise ValueError(f"Unsupported asset role '{probe_role}' for clip '{clip.id}'.")
            meta = probe_media(path, probe_role)
            asset_cache[aid] = (probe_role, path, meta)

        role, path, meta = asset_cache[aid]
        has_vid = role in ("raw", "reference", "image")
        has_aud = bool(meta.get("audio_codec")) if role in ("raw", "reference", "audio") else False
        dur_sec = float(meta["duration"]) if meta.get("duration") is not None else None

        resolved[clip.id] = ResolvedClipMedia(
            clip_id=clip.id,
            track_id=clip.track_id,
            media_asset_id=aid,
            file_path=str(path),
            role=role,
            clip_type=clip.clip_type,
            duration_sec=dur_sec,
            has_video=has_vid,
            has_audio=has_aud,
            width=meta.get("width"),
            height=meta.get("height"),
            video_codec=meta.get("video_codec"),
            audio_codec=meta.get("audio_codec"),
        )
    return resolved

