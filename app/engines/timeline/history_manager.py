"""Transactional, persistent SQLite Undo/Redo history manager."""

from __future__ import annotations

import sqlite3

from app.db.database import utc_now
from app.engines.timeline.models import TimelineHistoryEntry, TimelineHistoryResponse


def init_history_entry(
    conn: sqlite3.Connection,
    timeline_id: str,
    snapshot_json: str,
    operation: str = "initial_timeline",
) -> None:
    conn.execute(
        """
        INSERT INTO timeline_history (timeline_id, seq_index, operation, snapshot_json, created_at)
        VALUES (?, 0, ?, ?, ?)
        """,
        (timeline_id, operation, snapshot_json, utc_now()),
    )


def push_history_snapshot(
    conn: sqlite3.Connection,
    timeline_id: str,
    current_cursor: int,
    operation: str,
    snapshot_json: str,
) -> int:
    """Clear redo branch (> current_cursor), append new snapshot, return new cursor."""
    conn.execute(
        "DELETE FROM timeline_history WHERE timeline_id = ? AND seq_index > ?",
        (timeline_id, current_cursor),
    )
    new_cursor = current_cursor + 1
    conn.execute(
        """
        INSERT INTO timeline_history (timeline_id, seq_index, operation, snapshot_json, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (timeline_id, new_cursor, operation, snapshot_json, utc_now()),
    )
    return new_cursor


def get_snapshot_at(
    conn: sqlite3.Connection,
    timeline_id: str,
    seq_index: int,
) -> str | None:
    row = conn.execute(
        "SELECT snapshot_json FROM timeline_history WHERE timeline_id = ? AND seq_index = ?",
        (timeline_id, seq_index),
    ).fetchone()
    return str(row["snapshot_json"]) if row else None


def get_history_summary(
    conn: sqlite3.Connection,
    timeline_id: str,
    project_id: str,
    version: int,
    history_cursor: int,
) -> TimelineHistoryResponse:
    rows = conn.execute(
        "SELECT seq_index, operation, created_at FROM timeline_history WHERE timeline_id = ? ORDER BY seq_index ASC",
        (timeline_id,),
    ).fetchall()
    max_seq = max((int(r["seq_index"]) for r in rows), default=0)
    entries = [
        TimelineHistoryEntry(
            seq_index=int(r["seq_index"]),
            operation=str(r["operation"]),
            created_at=str(r["created_at"]),
            is_current=(int(r["seq_index"]) == history_cursor),
        )
        for r in rows
    ]
    return TimelineHistoryResponse(
        timeline_id=timeline_id,
        project_id=project_id,
        version=version,
        history_cursor=history_cursor,
        can_undo=(history_cursor > 0),
        can_redo=(history_cursor < max_seq),
        entries=entries,
    )

