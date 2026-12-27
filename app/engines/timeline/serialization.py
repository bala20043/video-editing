"""Timeline JSON serialization & Phase 2 Home summary compatibility helpers."""

from __future__ import annotations

import json
from typing import Any

from app.engines.timeline.models import EDLEntry, TimelineClip, Track


def serialize_state(
    tracks: list[Track],
    clips: list[TimelineClip],
    edl_entries: list[EDLEntry],
) -> str:
    return json.dumps(
        {
            "tracks": [t.model_dump() for t in tracks],
            "clips": [c.model_dump() for c in clips],
            "edl_entries": [e.model_dump() for e in edl_entries],
        }
    )


def deserialize_state(raw_json: str) -> tuple[list[Track], list[TimelineClip], list[EDLEntry]]:
    data = json.loads(raw_json or "{}")
    tracks = [Track.model_validate(t) for t in (data.get("tracks") or [])]
    clips = [TimelineClip.model_validate(c) for c in (data.get("clips") or [])]
    edl = [EDLEntry.model_validate(e) for e in (data.get("edl_entries") or [])]
    return tracks, clips, edl


def to_project_timeline_summary_dict(tracks: list[Track], clips: list[TimelineClip]) -> dict[str, Any]:
    """Keep `projects.timeline_json` synced for Phase 2 Home screen compatibility."""
    return {
        "schema_version": 5,
        "tracks": [
            {
                "id": t.id,
                "kind": t.track_type,
                "label": t.name,
                "muted": t.muted,
                "locked": t.locked,
                "visible": t.visible,
                "solo": t.solo,
                "allow_overlap": t.allow_overlap,
                "order_index": t.order_index,
            }
            for t in sorted(tracks, key=lambda x: x.order_index)
        ],
        "clips": [
            {
                "id": c.id,
                "track_id": c.track_id,
                "media_asset_id": c.media_asset_id,
                "clip_type": c.clip_type,
                "timeline_start": round(c.timeline_start_ms / 1000.0, 3),
                "duration": round(c.duration_ms / 1000.0, 3),
                "timeline_start_ms": c.timeline_start_ms,
                "duration_ms": c.duration_ms,
                "source_in_ms": c.source_in_ms,
                "source_out_ms": c.source_out_ms,
                "playback_speed": c.playback_speed,
                "label": c.label,
            }
            for c in sorted(clips, key=lambda x: (x.track_id, x.timeline_start_ms))
        ],
    }

