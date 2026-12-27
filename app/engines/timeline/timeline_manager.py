"""Transactional Professional Multitrack Timeline Manager (CRUD, EDL, Undo/Redo)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from app.db.database import get_conn, utc_now
from app.engines.editing_decisions.models import EditingDecisionPlan
from app.engines.timeline.clip_manager import add_clip, remove_clip, split_clip, update_clip
from app.engines.timeline.edit_operations import HistoryBoundaryError, TimelineConflictError
from app.engines.timeline.edl_builder import build_edl_from_plan
from app.engines.timeline.history_manager import (
    get_history_summary,
    get_snapshot_at,
    init_history_entry,
    push_history_snapshot,
)
from app.engines.timeline.models import (
    ClipCreateRequest,
    ClipSplitRequest,
    ClipUpdateRequest,
    EDLEntry,
    Timeline,
    TimelineClip,
    TimelineHistoryResponse,
    Track,
    TrackCreateRequest,
    TrackUpdateRequest,
)
from app.engines.timeline.serialization import (
    deserialize_state,
    serialize_state,
    to_project_timeline_summary_dict,
)
from app.engines.timeline.track_manager import add_track, default_tracks, remove_track, update_track
from app.engines.timeline.validation import validate_clip_media_reference, validate_timeline_full
from app.utils.files import validate_uuid


def _ensure_project(conn: sqlite3.Connection, project_id: str) -> str:
    pid = validate_uuid(project_id, "project_id")
    row = conn.execute("SELECT id FROM projects WHERE id = ?", (pid,)).fetchone()
    if not row:
        raise ValueError("Project not found.")
    return pid


def _ensure_timeline_row(conn: sqlite3.Connection, project_id: str) -> sqlite3.Row:
    pid = _ensure_project(conn, project_id)
    row = conn.execute("SELECT * FROM timelines WHERE project_id = ?", (pid,)).fetchone()
    if row:
        return row

    tid = str(uuid.uuid4())
    now = utc_now()
    tracks = default_tracks()
    clips: list[TimelineClip] = []
    edl: list[EDLEntry] = []
    snap = serialize_state(tracks, clips, edl)
    conn.execute(
        """
        INSERT INTO timelines (id, project_id, version, history_cursor, timeline_json, edl_json, created_at, updated_at)
        VALUES (?, ?, 1, 0, ?, '[]', ?, ?)
        """,
        (tid, pid, snap, now, now),
    )
    init_history_entry(conn, tid, snap, operation="initial_timeline")
    return conn.execute("SELECT * FROM timelines WHERE id = ?", (tid,)).fetchone()


def _row_to_timeline(row: sqlite3.Row) -> Timeline:
    tracks, clips, edl = deserialize_state(row["timeline_json"])
    return Timeline(
        timeline_id=row["id"],
        project_id=row["project_id"],
        version=int(row["version"]),
        history_cursor=int(row["history_cursor"]),
        tracks=tracks,
        clips=clips,
        edl_entries=edl,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _check_expected_version(row: sqlite3.Row, expected_version: int | None) -> None:
    if expected_version is not None and int(row["version"]) != int(expected_version):
        raise TimelineConflictError(
            f"Timeline version conflict: expected {expected_version}, current is {row['version']}."
        )


def _commit_mutation(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    tracks: list[Track],
    clips: list[TimelineClip],
    edl: list[EDLEntry],
    operation: str,
) -> Timeline:
    now = utc_now()
    snap = serialize_state(tracks, clips, edl)
    new_cursor = push_history_snapshot(conn, row["id"], int(row["history_cursor"]), operation, snap)
    new_version = int(row["version"]) + 1
    conn.execute(
        """
        UPDATE timelines
        SET version = ?, history_cursor = ?, timeline_json = ?, edl_json = ?, updated_at = ?
        WHERE id = ?
        """,
        (new_version, new_cursor, snap, json.dumps([e.model_dump() for e in edl]), now, row["id"]),
    )
    # Sync compact summary back to projects.timeline_json for Phase 2 Home compatibility
    conn.execute(
        "UPDATE projects SET timeline_json = ?, updated_at = ? WHERE id = ?",
        (json.dumps(to_project_timeline_summary_dict(tracks, clips)), now, row["project_id"]),
    )
    updated = conn.execute("SELECT * FROM timelines WHERE id = ?", (row["id"],)).fetchone()
    return _row_to_timeline(updated)


def get_timeline(project_id: str) -> Timeline:
    with get_conn() as conn:
        row = _ensure_timeline_row(conn, project_id)
        return _row_to_timeline(row)


def replace_timeline(
    project_id: str,
    tracks: list[Track],
    clips: list[TimelineClip],
    edl_entries: list[EDLEntry] | None = None,
    expected_version: int | None = None,
    operation: str = "replace_timeline",
) -> Timeline:
    with get_conn() as conn:
        row = _ensure_timeline_row(conn, project_id)
        _check_expected_version(row, expected_version)
        validate_timeline_full(conn, row["project_id"], tracks, clips, check_media=True)
        return _commit_mutation(conn, row, tracks, clips, edl_entries or [], operation)


def create_track_op(project_id: str, req: TrackCreateRequest) -> tuple[Timeline, Track]:
    with get_conn() as conn:
        row = _ensure_timeline_row(conn, project_id)
        tracks, clips, edl = deserialize_state(row["timeline_json"])
        new_tracks, created = add_track(tracks, req)
        tl = _commit_mutation(conn, row, new_tracks, clips, edl, f"add_track:{created.id}")
        return tl, created


def update_track_op(project_id: str, track_id: str, req: TrackUpdateRequest) -> tuple[Timeline, Track]:
    with get_conn() as conn:
        row = _ensure_timeline_row(conn, project_id)
        tracks, clips, edl = deserialize_state(row["timeline_json"])
        new_tracks, updated_t = update_track(tracks, track_id, req)
        tl = _commit_mutation(conn, row, new_tracks, clips, edl, f"update_track:{track_id}")
        return tl, updated_t


def delete_track_op(project_id: str, track_id: str) -> Timeline:
    with get_conn() as conn:
        row = _ensure_timeline_row(conn, project_id)
        tracks, clips, edl = deserialize_state(row["timeline_json"])
        new_tracks, new_clips = remove_track(tracks, clips, track_id)
        return _commit_mutation(conn, row, new_tracks, new_clips, edl, f"delete_track:{track_id}")


def create_clip_op(project_id: str, req: ClipCreateRequest) -> tuple[Timeline, TimelineClip]:
    with get_conn() as conn:
        row = _ensure_timeline_row(conn, project_id)
        _check_expected_version(row, req.expected_version)
        tracks, clips, edl = deserialize_state(row["timeline_json"])
        asset_row = conn.execute(
            "SELECT id, role, metadata_json, original_filename FROM media_assets WHERE id = ? AND project_id = ?",
            (req.media_asset_id, row["project_id"]),
        ).fetchone()
        if not asset_row:
            raise ValueError(f"Media asset '{req.media_asset_id}' not found in project.")
        new_clips, created = add_clip(tracks, clips, req, asset_row["role"], asset_row["original_filename"])
        validate_clip_media_reference(conn, row["project_id"], created)
        tl = _commit_mutation(conn, row, tracks, new_clips, edl, f"add_clip:{created.id}")
        return tl, created


def update_clip_op(project_id: str, clip_id: str, req: ClipUpdateRequest) -> tuple[Timeline, TimelineClip]:
    with get_conn() as conn:
        row = _ensure_timeline_row(conn, project_id)
        _check_expected_version(row, req.expected_version)
        tracks, clips, edl = deserialize_state(row["timeline_json"])
        new_clips, updated_c = update_clip(tracks, clips, clip_id, req)
        validate_clip_media_reference(conn, row["project_id"], updated_c)
        tl = _commit_mutation(conn, row, tracks, new_clips, edl, f"update_clip:{clip_id}")
        return tl, updated_c


def split_clip_op(
    project_id: str, clip_id: str, req: ClipSplitRequest
) -> tuple[Timeline, TimelineClip, TimelineClip]:
    with get_conn() as conn:
        row = _ensure_timeline_row(conn, project_id)
        _check_expected_version(row, req.expected_version)
        tracks, clips, edl = deserialize_state(row["timeline_json"])
        new_clips, left_c, right_c = split_clip(tracks, clips, clip_id, req)
        tl = _commit_mutation(conn, row, tracks, new_clips, edl, f"split_clip:{clip_id}")
        return tl, left_c, right_c


def delete_clip_op(project_id: str, clip_id: str, expected_version: int | None = None) -> Timeline:
    with get_conn() as conn:
        row = _ensure_timeline_row(conn, project_id)
        _check_expected_version(row, expected_version)
        tracks, clips, edl = deserialize_state(row["timeline_json"])
        new_clips = remove_clip(tracks, clips, clip_id)
        return _commit_mutation(conn, row, tracks, new_clips, edl, f"delete_clip:{clip_id}")


def generate_from_plan_op(
    project_id: str,
    plan_id: str,
    clear_existing_clips: bool = True,
    expected_version: int | None = None,
) -> Timeline:
    pl_id = validate_uuid(plan_id, "plan_id")
    with get_conn() as conn:
        row = _ensure_timeline_row(conn, project_id)
        _check_expected_version(row, expected_version)
        prow = conn.execute(
            "SELECT plan_json FROM editing_plans WHERE id = ? AND project_id = ?",
            (pl_id, row["project_id"]),
        ).fetchone()
        if not prow:
            raise ValueError(f"Editing decision plan '{pl_id}' not found in project.")
        plan = EditingDecisionPlan.model_validate(json.loads(prow["plan_json"]))

        tracks, existing_clips, _ = deserialize_state(row["timeline_json"])
        video_track = next((t for t in tracks if t.track_type == "video"), None)
        if not video_track:
            raise ValueError("Timeline has no video track to populate.")
        if video_track.locked:
            raise ValueError(f"Target video track '{video_track.id}' is locked.")

        edl, new_clips = build_edl_from_plan(conn, row["project_id"], plan, target_video_track_id=video_track.id)
        merged_clips = new_clips if clear_existing_clips else [*existing_clips, *new_clips]
        validate_timeline_full(conn, row["project_id"], tracks, merged_clips, check_media=True)
        return _commit_mutation(conn, row, tracks, merged_clips, edl, f"generate_from_plan:{pl_id}")


def undo_timeline(project_id: str) -> Timeline:
    with get_conn() as conn:
        row = _ensure_timeline_row(conn, project_id)
        cursor = int(row["history_cursor"])
        if cursor <= 0:
            raise HistoryBoundaryError("Nothing to undo; timeline is already at the earliest history state.")
        new_cursor = cursor - 1
        snap = get_snapshot_at(conn, row["id"], new_cursor)
        if snap is None:
            raise HistoryBoundaryError("Undo snapshot missing in history table.")
        tracks, clips, edl = deserialize_state(snap)
        now = utc_now()
        new_ver = int(row["version"]) + 1
        conn.execute(
            "UPDATE timelines SET version = ?, history_cursor = ?, timeline_json = ?, edl_json = ?, updated_at = ? WHERE id = ?",
            (new_ver, new_cursor, snap, json.dumps([e.model_dump() for e in edl]), now, row["id"]),
        )
        conn.execute(
            "UPDATE projects SET timeline_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(to_project_timeline_summary_dict(tracks, clips)), now, row["project_id"]),
        )
        updated = conn.execute("SELECT * FROM timelines WHERE id = ?", (row["id"],)).fetchone()
        return _row_to_timeline(updated)


def redo_timeline(project_id: str) -> Timeline:
    with get_conn() as conn:
        row = _ensure_timeline_row(conn, project_id)
        cursor = int(row["history_cursor"])
        new_cursor = cursor + 1
        snap = get_snapshot_at(conn, row["id"], new_cursor)
        if snap is None:
            raise HistoryBoundaryError("Nothing to redo; timeline is already at the latest history state.")
        tracks, clips, edl = deserialize_state(snap)
        now = utc_now()
        new_ver = int(row["version"]) + 1
        conn.execute(
            "UPDATE timelines SET version = ?, history_cursor = ?, timeline_json = ?, edl_json = ?, updated_at = ? WHERE id = ?",
            (new_ver, new_cursor, snap, json.dumps([e.model_dump() for e in edl]), now, row["id"]),
        )
        conn.execute(
            "UPDATE projects SET timeline_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(to_project_timeline_summary_dict(tracks, clips)), now, row["project_id"]),
        )
        updated = conn.execute("SELECT * FROM timelines WHERE id = ?", (row["id"],)).fetchone()
        return _row_to_timeline(updated)


def get_timeline_history(project_id: str) -> TimelineHistoryResponse:
    with get_conn() as conn:
        row = _ensure_timeline_row(conn, project_id)
        return get_history_summary(
            conn, row["id"], row["project_id"], int(row["version"]), int(row["history_cursor"])
        )

