"""Project context loader for dynamic agent planning."""

from __future__ import annotations

import json
from typing import Any

from app.db.database import get_conn
from app.utils.files import validate_uuid


def load_project_context(project_id: str) -> dict[str, Any]:
    """Read real project assets, existing profiles, and latest editing plan from SQLite."""
    pid = validate_uuid(project_id, "project_id")
    with get_conn() as conn:
        proj = conn.execute("SELECT id, name, aspect_ratio, resolution, fps FROM projects WHERE id = ?", (pid,)).fetchone()
        if not proj:
            raise ValueError("Project not found.")
        assets = [
            dict(r)
            for r in conn.execute(
                "SELECT id, role, original_filename, file_size FROM media_assets WHERE project_id = ? ORDER BY created_at ASC",
                (pid,),
            ).fetchall()
        ]
        ref_profiles = []
        for r in conn.execute(
            "SELECT id, profile_name, source_asset_ids_json, updated_at FROM reference_profiles WHERE project_id = ? ORDER BY updated_at DESC",
            (pid,),
        ).fetchall():
            d = dict(r)
            try:
                d["source_asset_ids"] = json.loads(d.pop("source_asset_ids_json", "[]") or "[]")
            except Exception:
                d["source_asset_ids"] = []
            ref_profiles.append(d)
        footage_profiles = [
            dict(r)
            for r in conn.execute(
                "SELECT id, profile_name, updated_at FROM footage_profiles WHERE project_id = ? ORDER BY updated_at DESC",
                (pid,),
            ).fetchall()
        ]
        plans = [
            dict(r)
            for r in conn.execute(
                "SELECT id, title, approval_status, updated_at FROM editing_plans WHERE project_id = ? ORDER BY updated_at DESC",
                (pid,),
            ).fetchall()
        ]

    return {
        "project": dict(proj),
        "raw_assets": [a for a in assets if a["role"] == "raw"],
        "reference_assets": [a for a in assets if a["role"] == "reference"],
        "audio_assets": [a for a in assets if a["role"] == "audio"],
        "image_assets": [a for a in assets if a["role"] == "image"],
        "all_assets": assets,
        "reference_profiles": ref_profiles,
        "footage_profiles": footage_profiles,
        "editing_plans": plans,
    }

