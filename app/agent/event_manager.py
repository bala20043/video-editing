"""Structured agent activity event persistence for the Antigravity-style Activity tab."""

from __future__ import annotations

import json
from typing import Any

from app.db.database import get_conn, utc_now


def record_event(
    run_id: str,
    event_type: str,
    stage: str,
    message: str,
    data: dict[str, Any] | None = None,
) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO agent_activity_events (run_id, event_type, stage, message, data_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (run_id, event_type, stage, message, json.dumps(data or {}), utc_now()),
        )
        return int(cur.lastrowid or 0)


def get_events(run_id: str, after_id: int = 0) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM agent_activity_events WHERE run_id = ? AND id > ? ORDER BY id ASC",
            (run_id, after_id),
        ).fetchall()
    return [
        {
            "id": r["id"],
            "run_id": r["run_id"],
            "event_type": r["event_type"],
            "stage": r["stage"],
            "message": r["message"],
            "data": json.loads(r["data_json"] or "{}"),
            "created_at": r["created_at"],
        }
        for r in rows
    ]

