"""SQLite CRUD store for Phase 7 OverlaySpec records."""

from __future__ import annotations

import json
import uuid

from app.db.database import get_conn, utc_now
from app.engines.overlays.models import OverlayCreateRequest, OverlaySpec, OverlayUpdateRequest
from app.engines.overlays.srt_parser import parse_srt
from app.engines.overlays.templates import get_template_defaults
from app.utils.files import validate_uuid


def create_overlay(project_id: str, req: OverlayCreateRequest) -> OverlaySpec:
    pid = validate_uuid(project_id, "project_id")
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM projects WHERE id = ?", (pid,)).fetchone():
            raise ValueError("Project not found.")

        defaults = get_template_defaults(req.template)
        cues = list(req.cues)
        if req.srt_text:
            cues = parse_srt(req.srt_text)

        merged: dict = {
            **defaults,
            "id": str(uuid.uuid4()),
            "project_id": pid,
            "template": req.template,
            "start_ms": req.start_ms,
            "duration_ms": req.duration_ms,
            "layer_index": req.layer_index,
            "opacity": req.opacity,
            "text": req.text,
            "subtitle_text": req.subtitle_text,
            "organization": req.organization,
            "location": req.location,
            "outline_color": req.outline_color,
            "graphic_kind": req.graphic_kind if req.graphic_kind is not None else defaults.get("graphic_kind"),
            "counter_from": req.counter_from,
            "counter_to": req.counter_to,
            "cues": [c.model_dump() for c in cues],
            "style": dict(req.style),
            "created_at": utc_now(),
            "updated_at": utc_now(),
        }
        if req.overlay_type:
            merged["overlay_type"] = req.overlay_type
        if req.position is not None:
            merged["position"] = req.position.model_dump()
        if req.width_pct is not None:
            merged["width_pct"] = req.width_pct
        if req.height_pct is not None:
            merged["height_pct"] = req.height_pct
        if req.animation_preset is not None:
            merged["animation_preset"] = req.animation_preset
        if req.entrance_animation is not None:
            merged["entrance_animation"] = req.entrance_animation
        if req.exit_animation is not None:
            merged["exit_animation"] = req.exit_animation
        if req.font is not None:
            merged["font"] = req.font.model_dump()
        if req.text_color is not None:
            merged["text_color"] = req.text_color
        if req.accent_color is not None:
            merged["accent_color"] = req.accent_color
        if req.background_color is not None:
            merged["background_color"] = req.background_color
        if req.background_opacity is not None:
            merged["background_opacity"] = req.background_opacity
        if req.shadow is not None:
            merged["shadow"] = req.shadow

        spec = OverlaySpec.model_validate(merged)
        conn.execute(
            """
            INSERT INTO overlays (id, project_id, overlay_type, template, start_ms, duration_ms, layer_index, spec_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                spec.id,
                pid,
                spec.overlay_type,
                spec.template,
                spec.start_ms,
                spec.duration_ms,
                spec.layer_index,
                json.dumps(spec.model_dump()),
                spec.created_at,
                spec.updated_at,
            ),
        )
        return spec


def list_overlays(project_id: str) -> list[OverlaySpec]:
    pid = validate_uuid(project_id, "project_id")
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT spec_json FROM overlays WHERE project_id = ? ORDER BY layer_index ASC, start_ms ASC",
            (pid,),
        ).fetchall()
    return [OverlaySpec.model_validate(json.loads(r["spec_json"])) for r in rows]


def get_overlay(project_id: str, overlay_id: str) -> OverlaySpec | None:
    pid = validate_uuid(project_id, "project_id")
    oid = validate_uuid(overlay_id, "overlay_id")
    with get_conn() as conn:
        row = conn.execute(
            "SELECT spec_json FROM overlays WHERE id = ? AND project_id = ?",
            (oid, pid),
        ).fetchone()
    if not row:
        return None
    return OverlaySpec.model_validate(json.loads(row["spec_json"]))


def update_overlay(project_id: str, overlay_id: str, req: OverlayUpdateRequest) -> OverlaySpec | None:
    existing = get_overlay(project_id, overlay_id)
    if not existing:
        return None
    data = existing.model_dump()
    for field in (
        "start_ms", "duration_ms", "layer_index", "width_pct", "height_pct", "opacity",
        "animation_preset", "entrance_animation", "exit_animation", "text", "subtitle_text",
        "text_color", "accent_color", "background_color", "background_opacity", "shadow",
    ):
        val = getattr(req, field)
        if val is not None:
            data[field] = val
    if req.position is not None:
        data["position"] = req.position.model_dump()
    if req.font is not None:
        data["font"] = req.font.model_dump()
    if req.cues is not None:
        data["cues"] = [c.model_dump() for c in req.cues]
    if req.style is not None:
        data["style"] = {**data.get("style", {}), **req.style}
    data["updated_at"] = utc_now()

    updated = OverlaySpec.model_validate(data)
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE overlays
            SET start_ms = ?, duration_ms = ?, layer_index = ?, spec_json = ?, updated_at = ?
            WHERE id = ? AND project_id = ?
            """,
            (
                updated.start_ms,
                updated.duration_ms,
                updated.layer_index,
                json.dumps(updated.model_dump()),
                updated.updated_at,
                updated.id,
                updated.project_id,
            ),
        )
    return updated


def delete_overlay(project_id: str, overlay_id: str) -> bool:
    pid = validate_uuid(project_id, "project_id")
    oid = validate_uuid(overlay_id, "overlay_id")
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM overlays WHERE id = ? AND project_id = ?", (oid, pid))
        return cur.rowcount > 0

