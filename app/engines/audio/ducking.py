"""Persistent background music ducking settings & smooth FFmpeg envelope builder."""

from __future__ import annotations

import json
import math

from app.db.database import get_conn, utc_now
from app.engines.audio.models import DuckingRegion, DuckingSettings, DuckingUpdateRequest
from app.utils.files import validate_uuid


def get_ducking_settings(project_id: str) -> DuckingSettings:
    pid = validate_uuid(project_id, "project_id")
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM audio_ducking_settings WHERE project_id = ?",
            (pid,),
        ).fetchone()
    if not row:
        return DuckingSettings(project_id=pid)
    regions = [DuckingRegion.model_validate(r) for r in json.loads(row["regions_json"] or "[]")]
    return DuckingSettings(
        project_id=pid,
        enabled=bool(row["enabled"]),
        duck_amount_db=float(row["duck_amount_db"]),
        attack_ms=int(row["attack_ms"]),
        release_ms=int(row["release_ms"]),
        regions=regions,
        updated_at=row["updated_at"],
    )


def save_ducking_settings(project_id: str, req: DuckingUpdateRequest) -> DuckingSettings:
    pid = validate_uuid(project_id, "project_id")
    now = utc_now()
    regions_clean = [r.model_dump() for r in req.regions if r.end_ms > r.start_ms]
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM projects WHERE id = ?", (pid,)).fetchone():
            raise ValueError("Project not found.")
        conn.execute(
            """
            INSERT INTO audio_ducking_settings (project_id, enabled, duck_amount_db, attack_ms, release_ms, regions_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(project_id) DO UPDATE SET
              enabled = excluded.enabled,
              duck_amount_db = excluded.duck_amount_db,
              attack_ms = excluded.attack_ms,
              release_ms = excluded.release_ms,
              regions_json = excluded.regions_json,
              updated_at = excluded.updated_at
            """,
            (
                pid,
                1 if req.enabled else 0,
                float(req.duck_amount_db),
                int(req.attack_ms),
                int(req.release_ms),
                json.dumps(regions_clean),
                now,
            ),
        )
    return get_ducking_settings(pid)


def build_ducking_gain_expr(settings: DuckingSettings) -> str | None:
    """Build a smooth attack/release FFmpeg volume expression lowering music during speech regions."""
    if not settings.enabled or not settings.regions:
        return None
    duck_lin = round(math.pow(10.0, settings.duck_amount_db / 20.0), 4)
    att = max(0.01, settings.attack_ms / 1000.0)
    rel = max(0.05, settings.release_ms / 1000.0)

    # Combine all active ducking windows with min() envelope
    exprs: list[str] = []
    for r in settings.regions[:20]:
        s = r.start_ms / 1000.0
        e = r.end_ms / 1000.0
        if e <= s:
            continue
        # Ramp down during [s - att, s], hold at duck_lin during [s, e], ramp up during [e, e + rel]
        s0 = max(0.0, s - att)
        e1 = e + rel
        ramp_down = f"(1-(1-{duck_lin})*(t-{s0:.3f})/{max(0.001, s - s0):.3f})"
        ramp_up = f"({duck_lin}+(1-{duck_lin})*(t-{e:.3f})/{rel:.3f})"
        win = f"if(lt(t,{s0:.3f}),1,if(lt(t,{s:.3f}),{ramp_down},if(lt(t,{e:.3f}),{duck_lin},if(lt(t,{e1:.3f}),{ramp_up},1))))"
        exprs.append(win)

    if not exprs:
        return None
    combined = exprs[0]
    for ex in exprs[1:]:
        combined = f"min({combined},{ex})"
    return combined

