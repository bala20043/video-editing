"""FFmpeg `freezedetect` frozen-frame detector (distinguishes intentional still images)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

from app.engines.quality_assurance.models import QAFinding, QAThresholds

_FSTART = re.compile(r"freeze_start:\s*([0-9.]+)")
_FEND = re.compile(r"freeze_end:\s*([0-9.]+)")
_FDUR = re.compile(r"freeze_duration:\s*([0-9.]+)")


def detect_frozen_frames(
    file_path: Path,
    duration_sec: float,
    thresholds: QAThresholds,
    has_still_image_clips: bool = False,
    timeout_sec: int = 120,
) -> list[QAFinding]:
    ffmpeg = os.environ.get("FRAMELAB_FFMPEG_PATH") or shutil.which("ffmpeg") or "ffmpeg"
    vf = f"scale=160:-2:flags=fast_bilinear,freezedetect=n=-55dB:d={thresholds.freeze_min_duration_sec}"
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostats", "-i", str(file_path), "-an", "-vf", vf, "-f", "null", "-"],
        capture_output=True, text=True, timeout=timeout_sec,
    )
    stderr = proc.stderr or ""
    intervals: list[tuple[float, float, float]] = []
    fs: float | None = None
    fe: float | None = None
    for line in stderr.splitlines():
        ms = _FSTART.search(line)
        if ms:
            fs = float(ms.group(1))
            continue
        me = _FEND.search(line)
        if me:
            fe = float(me.group(1))
            continue
        md = _FDUR.search(line)
        if md and fs is not None:
            dur = float(md.group(1))
            intervals.append((fs, fe if fe is not None else fs + dur, dur))
            fs = None
            fe = None
    if fs is not None and duration_sec > fs + thresholds.freeze_min_duration_sec:
        intervals.append((fs, duration_sec, duration_sec - fs))

    findings: list[QAFinding] = []
    for st, en, dur in intervals:
        sev = "info" if has_still_image_clips else "warning"
        msg = (
            f"Static/frozen frame segment ({st:.2f}s–{en:.2f}s, {dur:.2f}s)."
            + (" Timeline includes still-image clips; likely intentional." if has_still_image_clips else "")
        )
        findings.append(
            QAFinding(
                id=str(uuid.uuid4()),
                category="visual_quality",
                severity=sev,  # type: ignore[arg-type]
                code="FREEZE_DETECTED",
                message=msg,
                start_ms=int(round(st * 1000)),
                end_ms=int(round(en * 1000)),
                recommended_action="Confirm this static hold is intentional." if sev == "warning" else None,
            )
        )
    return findings

