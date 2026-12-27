"""Video integrity, full decode check, resolution & FPS checks."""

from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

from app.engines.quality_assurance.media_inspector import parse_fps
from app.engines.quality_assurance.models import QAFinding, QAThresholds


def _finding(category: str, severity: str, code: str, message: str, action: str | None = None) -> QAFinding:
    return QAFinding(
        id=str(uuid.uuid4()),
        category=category,  # type: ignore[arg-type]
        severity=severity,  # type: ignore[arg-type]
        code=code,
        message=message,
        recommended_action=action,
    )


def check_video_integrity(
    file_path: Path,
    probe: dict[str, Any],
    expected_audio: bool,
    run_full_decode: bool = True,
) -> tuple[list[QAFinding], bool]:
    """Return (findings, critical_failure)."""
    findings: list[QAFinding] = []
    if not probe.get("exists"):
        findings.append(_finding("video_integrity", "error", "FILE_MISSING", "Exported MP4 file does not exist.", "Re-run export render."))
        return findings, True
    if probe.get("size_bytes", 0) <= 0:
        findings.append(_finding("video_integrity", "error", "FILE_EMPTY", "Exported MP4 file is 0 bytes.", "Inspect FFmpeg stderr logs and re-render."))
        return findings, True
    if probe.get("error"):
        findings.append(_finding("video_integrity", "error", "CONTAINER_UNREADABLE", str(probe["error"]), "Re-encode export to MP4/H.264."))
        return findings, True

    v = probe.get("video_stream")
    a = probe.get("audio_stream")
    if not v:
        findings.append(_finding("video_integrity", "error", "MISSING_VIDEO_STREAM", "No video stream found in export.", "Verify timeline has visible video clips."))
        return findings, True

    if expected_audio and not a:
        findings.append(_finding("audio_quality", "error", "MISSING_EXPECTED_AUDIO", "Timeline expected audio, but exported MP4 has no audio stream.", "Check track mute/solo settings and audio codecs."))
    elif not expected_audio and not a:
        findings.append(_finding("audio_quality", "info", "INTENTIONAL_SILENT_EXPORT", "Export contains no audio stream (matches muted/silent timeline)."))

    dur = float((probe.get("format") or {}).get("duration") or 0.0)
    if dur <= 0:
        findings.append(_finding("video_integrity", "error", "INVALID_DURATION", f"Export duration is invalid ({dur}s)."))

    critical = any(f.severity == "error" and f.category == "video_integrity" for f in findings)

    if run_full_decode and not critical:
        ffmpeg = os.environ.get("FRAMELAB_FFMPEG_PATH") or shutil.which("ffmpeg") or "ffmpeg"
        dec = subprocess.run(
            [ffmpeg, "-v", "error", "-i", str(file_path), "-f", "null", "-"],
            capture_output=True, text=True, timeout=180,
        )
        if dec.returncode != 0 or (dec.stderr or "").strip():
            msg = (dec.stderr or "FFmpeg decode returned non-zero status.").strip()[-400:]
            findings.append(_finding("video_integrity", "error", "DECODE_ERROR", f"Full decode check failed: {msg}", "Re-render export."))
            critical = True

    return findings, critical


def check_resolution_and_fps(
    probe: dict[str, Any],
    expected_width: int | None,
    expected_height: int | None,
    expected_fps: int | None,
    thresholds: QAThresholds,
) -> list[QAFinding]:
    findings: list[QAFinding] = []
    v = probe.get("video_stream")
    if not v:
        return findings

    w, h = v.get("width"), v.get("height")
    if expected_width and expected_height and (w != expected_width or h != expected_height):
        findings.append(
            _finding(
                "export_configuration",
                "error",
                "RESOLUTION_MISMATCH",
                f"Actual resolution ({w}x{h}) does not match expected profile ({expected_width}x{expected_height}).",
                "Re-render with the requested profile.",
            )
        )

    actual_fps = parse_fps(v.get("r_frame_rate"))
    if actual_fps is None or actual_fps <= 0:
        findings.append(_finding("export_configuration", "error", "INVALID_FPS", "Video frame rate metadata is invalid or missing."))
    elif expected_fps and abs(actual_fps - float(expected_fps)) > thresholds.fps_tolerance:
        findings.append(
            _finding(
                "export_configuration",
                "warning",
                "FPS_MISMATCH",
                f"Actual frame rate ({actual_fps} fps) differs from expected ({expected_fps} fps).",
            )
        )
    return findings

