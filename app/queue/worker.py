"""Persistent SQLite-backed FIFO Job Queue with concurrency = 1, cancellation & restart recovery.

Phase 3 wires `reference_analysis` to the real Reference Video Intelligence Engine.
`assistant_instruction` remains a clearly identified PLACEHOLDER until Phase 4.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from typing import Any

from app.db.database import get_conn, utc_now

logger = logging.getLogger("framelab.queue")

_wake_event = threading.Event()
_stop_event = threading.Event()
_worker_thread: threading.Thread | None = None
_worker_lock = threading.Lock()


def add_event(job_id: str, event_type: str, message: str, data: dict[str, Any] | None = None) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO job_events (job_id, event_type, message, data_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (job_id, event_type, message, json.dumps(data or {}), utc_now()),
        )


def enqueue_job(project_id: str | None, job_type: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    job_id = str(uuid.uuid4())
    now = utc_now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO jobs (id, project_id, job_type, status, progress, stage, payload_json, created_at, updated_at)
            VALUES (?, ?, ?, 'queued', 0, 'Queued', ?, ?, ?)
            """,
            (job_id, project_id, job_type, json.dumps(payload or {}), now, now),
        )
        conn.execute(
            "INSERT INTO job_events (job_id, event_type, message, data_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (job_id, "queued", f"Job '{job_type}' added to FIFO queue.", json.dumps({}), now),
        )
    _wake_event.set()
    return get_job(job_id)  # type: ignore[return-value]


def row_to_job(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "job_type": row["job_type"],
        "status": row["status"],
        "progress": row["progress"],
        "stage": row["stage"],
        "result": json.loads(row["result_json"]) if row["result_json"] else None,
        "error_message": row["error_message"],
        "cancel_requested": bool(row["cancel_requested"]),
        "created_at": row["created_at"],
        "started_at": row["started_at"],
        "completed_at": row["completed_at"],
        "updated_at": row["updated_at"],
    }


def get_job(job_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return row_to_job(row) if row else None


def list_jobs(project_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    bounded = max(1, min(200, int(limit)))
    with get_conn() as conn:
        if project_id:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
                (project_id, bounded),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?",
                (bounded,),
            ).fetchall()
    return [row_to_job(r) for r in rows]


def get_job_events(job_id: str, after_id: int = 0) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM job_events WHERE job_id = ? AND id > ? ORDER BY id ASC",
            (job_id, after_id),
        ).fetchall()
    return [
        {
            "id": r["id"],
            "job_id": r["job_id"],
            "event_type": r["event_type"],
            "message": r["message"],
            "data": json.loads(r["data_json"] or "{}"),
            "created_at": r["created_at"],
        }
        for r in rows
    ]


def cancel_job(job_id: str) -> dict[str, Any] | None:
    now = utc_now()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return None
        status = row["status"]
        if status == "queued":
            conn.execute(
                "UPDATE jobs SET status = 'cancelled', stage = 'Cancelled', cancel_requested = 1, completed_at = ?, updated_at = ? WHERE id = ?",
                (now, now, job_id),
            )
            conn.execute(
                "INSERT INTO job_events (job_id, event_type, message, data_json, created_at) VALUES (?, 'cancelled', 'Job cancelled before execution.', '{}', ?)",
                (job_id, now),
            )
        elif status == "running":
            conn.execute(
                "UPDATE jobs SET cancel_requested = 1, stage = 'Cancelling...', updated_at = ? WHERE id = ?",
                (now, job_id),
            )
            conn.execute(
                "INSERT INTO job_events (job_id, event_type, message, data_json, created_at) VALUES (?, 'cancel_requested', 'Cancellation requested for running job.', '{}', ?)",
                (job_id, now),
            )
    return get_job(job_id)


def recover_stale_jobs() -> int:
    """On backend startup, mark any previously running jobs as failed (preserving artifacts)."""
    now = utc_now()
    with get_conn() as conn:
        rows = conn.execute("SELECT id FROM jobs WHERE status = 'running'").fetchall()
        for r in rows:
            conn.execute(
                """
                UPDATE jobs SET status = 'failed', stage = 'Interrupted',
                error_message = 'Job was interrupted by server restart; artifacts preserved for investigation.',
                completed_at = ?, updated_at = ? WHERE id = ?
                """,
                (now, now, r["id"]),
            )
            conn.execute(
                "INSERT INTO job_events (job_id, event_type, message, data_json, created_at) VALUES (?, 'failed', 'Marked failed after restart recovery.', '{}', ?)",
                (r["id"], now),
            )
        return len(rows)


def _update_progress(job_id: str, progress: int, stage: str) -> None:
    now = utc_now()
    with get_conn() as conn:
        conn.execute(
            "UPDATE jobs SET progress = ?, stage = ?, updated_at = ? WHERE id = ?",
            (max(0, min(100, progress)), stage, now, job_id),
        )
    add_event(job_id, "progress", stage, {"progress": progress})


def _is_cancel_requested(job_id: str) -> bool:
    with get_conn() as conn:
        row = conn.execute("SELECT cancel_requested FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return bool(row and row["cancel_requested"])


def _claim_next_fifo() -> dict[str, Any] | None:
    now = utc_now()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM jobs WHERE status = 'queued' ORDER BY created_at ASC LIMIT 1"
        ).fetchone()
        if not row:
            return None
        cur = conn.execute(
            "UPDATE jobs SET status = 'running', stage = 'Starting', started_at = ?, updated_at = ? WHERE id = ? AND status = 'queued'",
            (now, now, row["id"]),
        )
        if cur.rowcount == 0:
            return None
        conn.execute(
            "INSERT INTO job_events (job_id, event_type, message, data_json, created_at) VALUES (?, 'started', 'Worker claimed job (concurrency=1).', '{}', ?)",
            (row["id"], now),
        )
        updated = conn.execute("SELECT * FROM jobs WHERE id = ?", (row["id"],)).fetchone()
        return {"job": row_to_job(updated), "payload": json.loads(updated["payload_json"] or "{}")}


def _execute_job(job: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    """Dispatch real Phase 3 handlers and explicit Phase 4 placeholders."""
    job_id = job["id"]
    job_type = job["job_type"]

    def _progress(pct: int, stage: str, msg: str) -> None:
        now = utc_now()
        with get_conn() as conn:
            conn.execute(
                "UPDATE jobs SET progress = ?, stage = ?, updated_at = ? WHERE id = ?",
                (max(0, min(100, pct)), stage, now, job_id),
            )
        add_event(job_id, "progress", msg, {"progress": pct, "stage": stage})

    if job_type == "reference_analysis":
        from app.engines.reference_intel.analyzer import run_reference_analysis

        return run_reference_analysis(
            job_id=job_id,
            project_id=job["project_id"] or "",
            asset_ids=payload.get("asset_ids") or [],
            profile_name=payload.get("profile_name") or "",
            scene_threshold=float(payload.get("scene_threshold", 10.0)),
            progress_cb=_progress,
            cancel_check=lambda: _is_cancel_requested(job_id),
        )

    if job_type == "footage_analysis":
        from app.engines.footage_intel.footage_analyzer import run_footage_analysis

        return run_footage_analysis(
            job_id=job_id,
            project_id=job["project_id"] or "",
            asset_ids=payload.get("asset_ids"),
            profile_name=payload.get("profile_name") or "",
            scene_threshold=float(payload.get("scene_threshold", 10.0)),
            progress_cb=_progress,
            cancel_check=lambda: _is_cancel_requested(job_id),
        )

    if job_type == "agent_run":
        from app.agent.orchestrator import run_agent_orchestrator

        return run_agent_orchestrator(
            run_id=payload["run_id"],
            job_id=job_id,
            project_id=job["project_id"] or "",
            instruction=payload.get("instruction") or "",
            progress_cb=_progress,
            cancel_check=lambda: _is_cancel_requested(job_id),
        )

    if job_type == "render_video":
        from app.engines.rendering.render_manager import execute_render_job

        return execute_render_job(
            job_id=job_id,
            project_id=job["project_id"] or "",
            profile_dict=payload.get("profile") or {},
            output_name=payload.get("output_name"),
            progress_cb=_progress,
            cancel_check=lambda: _is_cancel_requested(job_id),
        )

    if job_type == "overlay_preview":
        from app.engines.overlays.overlay_store import get_overlay, list_overlays
        from app.engines.overlays.remotion_runner import render_overlay_asset
        from app.services.storage import get_job_tmp_dir

        pid = job["project_id"] or ""
        oid = payload.get("overlay_id")
        spec = get_overlay(pid, oid) if oid else (list_overlays(pid)[0] if list_overlays(pid) else None)
        if not spec:
            raise ValueError("Overlay not found for preview.")
        _progress(25, "rendering_overlay", f"Rendering Remotion overlay '{spec.template}'.")
        out_path = render_overlay_asset(
            spec,
            width=int(payload.get("width", 640)),
            height=int(payload.get("height", 360)),
            fps=int(payload.get("fps", 24)),
            work_dir=get_job_tmp_dir(job_id),
            cancel_check=lambda: _is_cancel_requested(job_id),
        )
        return {
            "placeholder": False,
            "overlay_id": spec.id,
            "asset_path": str(out_path),
            "file_size": out_path.stat().st_size,
        }

    if job_type == "qa_check":
        from app.engines.quality_assurance.models import QAThresholds
        from app.engines.quality_assurance.qa_manager import run_export_qa

        th_raw = payload.get("thresholds")
        th = QAThresholds.model_validate(th_raw) if th_raw else None
        rep = run_export_qa(
            project_id=job["project_id"] or "",
            export_id=payload["export_id"],
            thresholds=th,
            progress_cb=_progress,
        )
        return {
            "placeholder": False,
            "report_id": rep.report_id,
            "overall_status": rep.overall_status,
            "overall_score": rep.overall_score,
            "finding_count": len(rep.findings),
        }

    _update_progress(job_id, 25, f"Placeholder handler active for {job_type}")
    time.sleep(0.05)
    if _is_cancel_requested(job_id):
        raise InterruptedError("Cancelled by user.")

    if job_type == "assistant_instruction":
        return {
            "placeholder": True,
            "engine": "editing_decision_engine (Phase 4 pending)",
            "message": "Assistant instruction received and logged. Real AI editing planner will be implemented in Phase 4.",
            "instruction": payload.get("instruction", ""),
        }
    return {
        "placeholder": True,
        "message": f"Placeholder completed for job_type='{job_type}'.",
    }


def _run_loop() -> None:
    logger.info("FrameLab FIFO queue worker started (concurrency=1)")
    while not _stop_event.is_set():
        claimed = _claim_next_fifo()
        if not claimed:
            _wake_event.wait(timeout=0.5)
            _wake_event.clear()
            continue

        job = claimed["job"]
        job_id = job["id"]
        try:
            result = _execute_job(job, claimed["payload"])
            if _is_cancel_requested(job_id):
                raise InterruptedError("Cancelled by user.")
            now = utc_now()
            is_placeholder = bool(result.get("placeholder", False))
            done_stage = "Completed (placeholder)" if is_placeholder else "completed"
            done_msg = "Placeholder job finished." if is_placeholder else "Reference analysis completed."
            with get_conn() as conn:
                conn.execute(
                    "UPDATE jobs SET status = 'completed', progress = 100, stage = ?, result_json = ?, completed_at = ?, updated_at = ? WHERE id = ?",
                    (done_stage, json.dumps(result), now, now, job_id),
                )
            add_event(job_id, "completed", done_msg, result)
        except InterruptedError as exc:
            now = utc_now()
            with get_conn() as conn:
                conn.execute(
                    "UPDATE jobs SET status = 'cancelled', stage = 'Cancelled', error_message = ?, completed_at = ?, updated_at = ? WHERE id = ?",
                    (str(exc), now, now, job_id),
                )
            add_event(job_id, "cancelled", str(exc))
        except Exception as exc:
            now = utc_now()
            with get_conn() as conn:
                conn.execute(
                    "UPDATE jobs SET status = 'failed', stage = 'Failed', error_message = ?, completed_at = ?, updated_at = ? WHERE id = ?",
                    (str(exc)[:1000], now, now, job_id),
                )
            add_event(job_id, "failed", str(exc)[:500])


def start_worker() -> None:
    global _worker_thread
    with _worker_lock:
        if _worker_thread and _worker_thread.is_alive():
            return
        _stop_event.clear()
        _worker_thread = threading.Thread(target=_run_loop, daemon=True, name="framelab-fifo-worker")
        _worker_thread.start()


def stop_worker() -> None:
    _stop_event.set()
    _wake_event.set()
    if _worker_thread and _worker_thread.is_alive():
        _worker_thread.join(timeout=2.0)

