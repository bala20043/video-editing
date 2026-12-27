"""Orchestrator for Phase 6 FFmpeg rendering pipeline & render_outputs persistence."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Callable

from app import config
from app.db.database import get_conn, utc_now
from app.engines.rendering.cleanup_manager import cleanup_render_tmp
from app.engines.rendering.command_builder import build_ffmpeg_command
from app.engines.rendering.ffmpeg_runner import run_ffmpeg_with_progress
from app.engines.rendering.media_resolver import resolve_timeline_media
from app.engines.rendering.models import RenderOutputRecord, RenderProfile
from app.engines.rendering.render_validator import validate_rendered_output
from app.engines.timeline.timeline_manager import get_timeline
from app.services.storage import create_project_dirs, get_job_tmp_dir
from app.utils.files import ensure_within, sanitize_original_filename, validate_uuid

ProgressCallback = Callable[[int, str, str], None]
CancelCheck = Callable[[], bool]


def _noop_progress(_pct: int, _stage: str, _msg: str) -> None:
    return None


def _noop_cancel() -> bool:
    return False


def _row_to_record(row: Any) -> RenderOutputRecord:
    return RenderOutputRecord(
        id=row["id"],
        job_id=row["job_id"],
        project_id=row["project_id"],
        timeline_version=int(row["timeline_version"]),
        profile_name=row["profile_name"],
        storage_path=row["storage_path"],
        output_filename=row["output_filename"],
        file_size=int(row["file_size"]),
        duration_ms=int(row["duration_ms"]),
        status=row["status"],
        profile=json.loads(row["profile_json"] or "{}"),
        validation=json.loads(row["validation_json"] or "{}"),
        metadata=json.loads(row["metadata_json"] or "{}"),
        error_message=row["error_message"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def create_render_record(
    job_id: str,
    project_id: str,
    timeline_version: int,
    profile: RenderProfile,
) -> RenderOutputRecord:
    rid = str(uuid.uuid4())
    now = utc_now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO render_outputs
              (id, job_id, project_id, timeline_version, profile_name, status, profile_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'queued', ?, ?, ?)
            """,
            (rid, job_id, project_id, timeline_version, profile.preset, json.dumps(profile.model_dump()), now, now),
        )
        row = conn.execute("SELECT * FROM render_outputs WHERE id = ?", (rid,)).fetchone()
    return _row_to_record(row)


def _update_render_record(job_id: str, **fields: Any) -> None:
    if not fields:
        return
    fields["updated_at"] = utc_now()
    cols = ", ".join(f"{k} = ?" for k in fields)
    vals = [*fields.values(), job_id]
    with get_conn() as conn:
        conn.execute(f"UPDATE render_outputs SET {cols} WHERE job_id = ?", vals)


def get_render_by_job(job_id: str) -> RenderOutputRecord | None:
    jid = validate_uuid(job_id, "job_id")
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM render_outputs WHERE job_id = ?", (jid,)).fetchone()
    return _row_to_record(row) if row else None


def list_renders_for_project(project_id: str, limit: int = 50) -> list[RenderOutputRecord]:
    pid = validate_uuid(project_id, "project_id")
    bounded = max(1, min(200, int(limit)))
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM render_outputs WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
            (pid, bounded),
        ).fetchall()
    return [_row_to_record(r) for r in rows]


def execute_render_job(
    job_id: str,
    project_id: str,
    profile_dict: dict[str, Any],
    output_name: str | None = None,
    progress_cb: ProgressCallback | None = None,
    cancel_check: CancelCheck | None = None,
) -> dict[str, Any]:
    """Run the full Phase 6 pipeline: Validate -> Resolve -> Build -> Render -> Validate -> Persist."""
    cb = progress_cb or _noop_progress
    cancelled = cancel_check or _noop_cancel
    profile = RenderProfile.model_validate(profile_dict)
    pid = validate_uuid(project_id, "project_id")

    _update_render_record(job_id, status="running")
    tmp_dir = get_job_tmp_dir(job_id)

    try:
        cb(5, "validating_timeline", "Loading and validating Phase 5 timeline.")
        timeline = get_timeline(pid)
        if not timeline.clips:
            raise ValueError("Cannot render an empty timeline (no clips).")

        cb(10, "resolving_media", "Resolving source media assets via storage and FFprobe.")
        with get_conn() as conn:
            resolved = resolve_timeline_media(conn, pid, timeline)

        cb(15, "building_ffmpeg_commands", "Building low-RAM CPU FFmpeg command graph.")
        pdir = create_project_dirs(pid)
        exports_dir = ensure_within(pdir, pdir / "exports")
        exports_dir.mkdir(parents=True, exist_ok=True)

        unique_id = uuid.uuid4().hex[:8]
        if output_name:
            base_safe = Path(sanitize_original_filename(output_name)).stem
            out_filename = f"{base_safe}_{unique_id}.mp4"
        else:
            out_filename = f"framelab_{profile.preset}_{unique_id}.mp4"
        out_path = ensure_within(exports_dir, exports_dir / out_filename)
        script_path = tmp_dir / "filter_graph.txt"

        cmd, plan_meta = build_ffmpeg_command(
            timeline, resolved, profile, out_path, filter_script_path=script_path
        )

        # Save diagnostic command for failed-job troubleshooting
        (tmp_dir / "command.json").write_text(json.dumps({"cmd": cmd, "meta": {k: v for k, v in plan_meta.items() if k != "filter_graph"}}, indent=2), encoding="utf-8")

        def _ff_progress(pct: int, _stage: str, msg: str, eta: float | None) -> None:
            mapped = 18 + int((pct / 100.0) * 70)
            extra = f" (ETA ~{eta:.1f}s)" if eta is not None else ""
            cb(mapped, "rendering_video", f"{msg}{extra}")

        cb(18, "rendering_video", f"Starting FFmpeg CPU render ({profile.width}x{profile.height} @ {profile.fps}fps).")
        rc, stderr = run_ffmpeg_with_progress(
            cmd,
            total_duration_ms=int(plan_meta["total_duration_ms"]),
            progress_cb=_ff_progress,
            cancel_check=cancelled,
        )
        if rc != 0:
            (tmp_dir / "ffmpeg_stderr.log").write_text(stderr, encoding="utf-8")
            raise RuntimeError(f"FFmpeg exited with code {rc}: {stderr[-400:]}")

        # Optional Phase 7 Remotion kinetic overlay composition stage
        from app.engines.overlays.compositor import compose_overlays_onto_video
        from app.engines.overlays.overlay_store import list_overlays
        from app.engines.overlays.remotion_runner import render_overlay_asset

        project_overlays = list_overlays(pid)
        if project_overlays:
            cb(89, "rendering_overlays", f"Rendering {len(project_overlays)} Remotion kinetic overlay(s).")
            rendered_items = []
            for spec in project_overlays:
                ov_path = render_overlay_asset(
                    spec,
                    width=profile.width,
                    height=profile.height,
                    fps=profile.fps,
                    work_dir=tmp_dir / "overlays",
                    cancel_check=cancelled,
                )
                rendered_items.append((spec, ov_path))
            base_copy = tmp_dir / "base_before_overlays.mp4"
            out_path.replace(base_copy)
            compose_overlays_onto_video(base_copy, rendered_items, out_path)

        cb(90, "validating_export", "Validating rendered MP4 with FFprobe and full decode check.")
        val = validate_rendered_output(
            out_path,
            profile=profile,
            expected_duration_ms=int(plan_meta["total_duration_ms"]),
            expected_audio=bool(plan_meta["expected_audio"]),
        )
        if not val.valid:
            (tmp_dir / "validation_failed.json").write_text(json.dumps(val.model_dump(), indent=2), encoding="utf-8")
            raise RuntimeError("Rendered export failed validation: " + "; ".join(val.errors))

        rel_path = out_path.relative_to(config.DATA_ROOT).as_posix()
        meta_json = {
            "width": val.width,
            "height": val.height,
            "fps": val.fps,
            "video_codec": val.video_codec,
            "audio_codec": val.audio_codec,
            "has_audio": val.has_audio_stream,
            "duration_ms": val.duration_ms,
        }
        _update_render_record(
            job_id,
            status="completed",
            storage_path=rel_path,
            output_filename=out_filename,
            file_size=val.file_size_bytes,
            duration_ms=val.duration_ms,
            validation_json=json.dumps(val.model_dump()),
            metadata_json=json.dumps(meta_json),
        )

        cleanup_render_tmp(job_id, success=True)
        cb(100, "completed", f"Render completed and validated: {out_filename}")
        return {
            "placeholder": False,
            "output_filename": out_filename,
            "storage_path": rel_path,
            "file_size": val.file_size_bytes,
            "duration_ms": val.duration_ms,
            "validation": val.model_dump(),
            "metadata": meta_json,
        }
    except InterruptedError as exc:
        _update_render_record(job_id, status="cancelled", error_message=str(exc))
        # Clean only this cancelled job's tmp directory
        cleanup_render_tmp(job_id, success=True)
        raise
    except Exception as exc:
        _update_render_record(job_id, status="failed", error_message=str(exc)[:1000])
        # Preserve tmp_dir diagnostics for failed renders
        raise

