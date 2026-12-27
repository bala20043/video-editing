"""Build validated Edit Decision List (EDL) entries from real Phase 4 EditingDecisionPlans."""

from __future__ import annotations

import sqlite3
import uuid

from app.engines.editing_decisions.models import EditingDecisionPlan
from app.engines.timeline.models import EDLEntry, TimelineClip


def build_edl_from_plan(
    conn: sqlite3.Connection,
    project_id: str,
    plan: EditingDecisionPlan,
    target_video_track_id: str = "V1",
) -> tuple[list[EDLEntry], list[TimelineClip]]:
    """Convert real Phase 4 selected shots into integer-ms EDL entries & timeline clips.

    Validates every referenced media asset exists in this project. Never invents footage.
    """
    if plan.project_id != project_id:
        raise ValueError("Editing decision plan belongs to a different project.")

    ref_id = plan.reference_profile_ids[0] if plan.reference_profile_ids else None
    edl_entries: list[EDLEntry] = []
    clips: list[TimelineClip] = []
    cursor_ms = 0

    for shot in sorted(plan.selected_shots, key=lambda s: s.order_index):
        row = conn.execute(
            "SELECT id, role, original_filename FROM media_assets WHERE id = ? AND project_id = ?",
            (shot.asset_id, project_id),
        ).fetchone()
        if not row:
            raise ValueError(
                f"Plan references missing media asset '{shot.asset_id}' in project '{project_id}'."
            )

        src_in_ms = max(0, int(round(shot.source_start_ms if hasattr(shot, "source_start_ms") else shot.source_start_sec * 1000)))
        src_out_ms = int(round(shot.source_end_sec * 1000))
        if src_out_ms <= src_in_ms:
            raise ValueError(
                f"Invalid source range for shot '{shot.shot_id}': [{src_in_ms}, {src_out_ms}] ms."
            )

        suggested_ms = int(round(shot.suggested_duration_sec * 1000))
        # Use suggested duration clamped to source span (no fabricated extension)
        max_span_ms = src_out_ms - src_in_ms
        dur_ms = max(1, min(max_span_ms, suggested_ms)) if suggested_ms > 0 else max_span_ms
        effective_out_ms = src_in_ms + dur_ms

        effects = {
            "transition_in": shot.suggested_transition_in,
            "story_role": shot.story_role,
            "colour_direction": plan.style_matching.colour_direction if plan.style_matching.reference_profile_used else "none",
        }
        entry = EDLEntry(
            edl_id=str(uuid.uuid4()),
            source_media_id=shot.asset_id,
            source_in_ms=src_in_ms,
            source_out_ms=effective_out_ms,
            timeline_position_ms=cursor_ms,
            track_id=target_video_track_id,
            playback_speed=1.0,
            clip_type="video",
            effects=effects,
            reference_profile_id=ref_id,
            decision_plan_id=plan.plan_id,
            reason=shot.reason,
        )
        edl_entries.append(entry)

        clip = TimelineClip(
            id=str(uuid.uuid4()),
            track_id=target_video_track_id,
            media_asset_id=shot.asset_id,
            clip_type="video",
            source_in_ms=src_in_ms,
            source_out_ms=effective_out_ms,
            timeline_start_ms=cursor_ms,
            duration_ms=dur_ms,
            playback_speed=1.0,
            label=f"{row['original_filename']} ({shot.shot_id})",
            effects=effects,
            metadata={
                "edl_id": entry.edl_id,
                "shot_id": shot.shot_id,
                "decision_plan_id": plan.plan_id,
                "reference_profile_id": ref_id,
                "reason": shot.reason,
            },
        )
        clips.append(clip)
        cursor_ms += dur_ms

    return edl_entries, clips

