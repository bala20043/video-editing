"""QA Engine Orchestrator & SQLite persistence (`qa_reports` + `qa_findings`)."""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from app import config
from app.db.database import get_conn, utc_now
from app.engines.overlays.overlay_store import list_overlays
from app.engines.quality_assurance import ENGINE_VERSION
from app.engines.quality_assurance.audio_quality import check_audio_quality
from app.engines.quality_assurance.av_sync import check_av_sync
from app.engines.quality_assurance.black_frame_detector import detect_black_frames
from app.engines.quality_assurance.freeze_detector import detect_frozen_frames
from app.engines.quality_assurance.media_inspector import get_tool_versions, inspect_export
from app.engines.quality_assurance.models import QACategory, QAFinding, QAReport, QAThresholds
from app.engines.quality_assurance.overlay_visibility import check_overlays_and_subtitles
from app.engines.quality_assurance.quality_scorer import score_qa_findings
from app.engines.quality_assurance.report_generator import build_qa_summary
from app.engines.quality_assurance.video_integrity import check_resolution_and_fps, check_video_integrity
from app.utils.files import ensure_within, validate_uuid

ProgressCallback = Callable[[int, str, str], None]


def save_qa_report(report: QAReport) -> QAReport:
    payload = json.dumps(report.model_dump())
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO qa_reports (id, project_id, render_job_id, export_id, overall_status, overall_score, summary, report_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report.report_id,
                report.project_id,
                report.render_job_id,
                report.export_id,
                report.overall_status,
                report.overall_score,
                report.summary,
                payload,
                report.analysis_timestamp,
            ),
        )
        for f in report.findings:
            conn.execute(
                """
                INSERT INTO qa_findings (id, report_id, category, severity, code, message, start_ms, end_ms, recommended_action, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f.id,
                    report.report_id,
                    f.category,
                    f.severity,
                    f.code,
                    f.message,
                    f.start_ms,
                    f.end_ms,
                    f.recommended_action,
                    report.analysis_timestamp,
                ),
            )
    return report


def load_qa_report(report_id: str) -> QAReport | None:
    rid = validate_uuid(report_id, "report_id")
    with get_conn() as conn:
        row = conn.execute("SELECT report_json FROM qa_reports WHERE id = ?", (rid,)).fetchone()
    if not row:
        return None
    return QAReport.model_validate(json.loads(row["report_json"]))


def list_qa_reports(project_id: str, limit: int = 50) -> list[QAReport]:
    pid = validate_uuid(project_id, "project_id")
    bounded = max(1, min(200, int(limit)))
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT report_json FROM qa_reports WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
            (pid, bounded),
        ).fetchall()
    return [QAReport.model_validate(json.loads(r["report_json"])) for r in rows]


def run_export_qa(
    project_id: str,
    export_id: str,
    thresholds: QAThresholds | None = None,
    progress_cb: ProgressCallback | None = None,
) -> QAReport:
    """Inspect an actual rendered MP4 file from `render_outputs` and persist a QAReport."""
    t0 = time.monotonic()
    cb = progress_cb or (lambda _p, _s, _m: None)
    th = thresholds or QAThresholds()
    pid = validate_uuid(project_id, "project_id")
    eid = validate_uuid(export_id, "export_id")

    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM render_outputs WHERE id = ? AND project_id = ?",
            (eid, pid),
        ).fetchone()
    if not row:
        raise ValueError(f"Export '{eid}' not found in project '{pid}'.")

    storage_path = row["storage_path"] or ""
    file_path = ensure_within(config.PROJECTS_ROOT, (config.DATA_ROOT / storage_path).resolve()) if storage_path else Path("__missing__.mp4")
    profile = json.loads(row["profile_json"] or "{}")
    val_meta = json.loads(row["validation_json"] or "{}")
    expected_audio = bool(val_meta.get("expected_audio", False))

    findings: list[QAFinding] = []
    performed: list[str] = []
    skipped: list[str] = []
    inconclusive: list[str] = []
    skipped_cats: set[QACategory] = set()
    inconc_cats: set[QACategory] = set()

    cb(10, "qa_inspecting", "Inspecting rendered export metadata with FFprobe.")
    probe = inspect_export(file_path)
    performed.append("metadata_inspection")

    cb(25, "qa_video_integrity", "Verifying video integrity and full decode.")
    int_findings, critical = check_video_integrity(file_path, probe, expected_audio=expected_audio)
    findings.extend(int_findings)
    performed.append("video_integrity")

    duration_sec = float((probe.get("format") or {}).get("duration") or 0.0)
    duration_ms = int(round(duration_sec * 1000))
    has_audio = probe.get("audio_stream") is not None

    if not critical:
        cb(40, "qa_resolution_fps", "Checking resolution and frame rate against profile.")
        findings.extend(
            check_resolution_and_fps(
                probe,
                expected_width=profile.get("width"),
                expected_height=profile.get("height"),
                expected_fps=profile.get("fps"),
                thresholds=th,
            )
        )
        performed.append("resolution_fps")

        cb(55, "qa_black_frames", "Detecting suspicious black-frame intervals.")
        findings.extend(detect_black_frames(file_path, duration_sec, th))
        performed.append("black_frame_detection")

        cb(68, "qa_freeze_frames", "Detecting long frozen-frame segments.")
        findings.extend(detect_frozen_frames(file_path, duration_sec, th))
        performed.append("freeze_detection")

        cb(80, "qa_audio_quality", "Analyzing audio loudness, clipping, and silence.")
        if has_audio:
            aud_findings, _ = check_audio_quality(file_path, has_audio=True, thresholds=th)
            findings.extend(aud_findings)
            performed.append("audio_quality")
        else:
            skipped.append("audio_quality")
            skipped_cats.add("audio_quality")

        cb(88, "qa_av_sync", "Checking audio/video synchronization.")
        sync_findings, sync_inc = check_av_sync(probe, th)
        findings.extend(sync_findings)
        if sync_inc:
            inconclusive.append("av_sync")
            inconc_cats.add("synchronization")
        else:
            performed.append("av_sync")

        cb(94, "qa_overlays", "Validating overlay and subtitle metadata bounds.")
        overlays = list_overlays(pid)
        ov_findings, ov_inc = check_overlays_and_subtitles(overlays, duration_ms)
        findings.extend(ov_findings)
        if ov_inc:
            inconclusive.append("overlay_visual_ocr")
        performed.append("overlay_integrity")
    else:
        for s in ("resolution_fps", "black_frame_detection", "freeze_detection", "audio_quality", "av_sync", "overlay_integrity"):
            skipped.append(s)
        skipped_cats.update({"visual_quality", "audio_quality", "synchronization", "export_configuration", "overlay_integrity"})

    score, status, cat_scores = score_qa_findings(
        findings,
        skipped_categories=skipped_cats,
        inconclusive_categories=inconc_cats,
        critical_failure=critical,
    )
    summary = build_qa_summary(status, score, findings, performed, skipped)
    elapsed_ms = int(round((time.monotonic() - t0) * 1000))

    report = QAReport(
        report_id=str(uuid.uuid4()),
        project_id=pid,
        render_job_id=row["job_id"],
        export_id=eid,
        file_path=storage_path,
        file_size_bytes=int(probe.get("size_bytes") or 0),
        analysis_timestamp=utc_now(),
        tool_versions=get_tool_versions(),
        overall_status=status,
        overall_score=score,
        category_scores=cat_scores,
        findings=findings,
        checks_performed=performed,
        checks_skipped=skipped,
        checks_inconclusive=inconclusive,
        summary=summary,
        processing_duration_ms=elapsed_ms,
        engine_version=ENGINE_VERSION,
    )
    saved = save_qa_report(report)
    cb(100, "completed", f"QA completed: {saved.overall_status} (score={saved.overall_score})")
    return saved

