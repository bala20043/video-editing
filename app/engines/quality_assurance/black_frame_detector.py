"""FFmpeg `blackdetect` black-frame detector (distinguishes intentional transitions from long errors)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

from app.engines.quality_assurance.models import QAFinding, QAThresholds

_BLACK_RE = re.compile(r"black_start:([0-9.]+)\s+black_end:([0-9.]+)\s+black_duration:([0-9.]+)")


def detect_black_frames(
    file_path: Path,
    duration_sec: float,
    thresholds: QAThresholds,
    timeout_sec: int = 120,
) -> list[QAFinding]:
    ffmpeg = os.environ.get("FRAMELAB_FFMPEG_PATH") or shutil.which("ffmpeg") or "ffmpeg"
    vf = f"scale=160:-2:flags=fast_bilinear,blackdetect=d={thresholds.black_min_duration_sec}:pix_th={thresholds.black_pix_th}"
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostats", "-i", str(file_path), "-an", "-vf", vf, "-f", "null", "-"],
        capture_output=True, text=True, timeout=timeout_sec,
    )
    findings: list[QAFinding] = []
    for m in _BLACK_RE.finditer(proc.stderr or ""):
        st = float(m.group(1))
        en = float(m.group(2))
        dur = float(m.group(3))
        is_boundary = (st <= 0.2) or (duration_sec > 0 and en >= duration_sec - 0.2)
        if is_boundary and dur <= 1.2:
            sev = "info"
            code = "BLACK_BOUNDARY"
            msg = f"Short black interval at boundary ({st:.2f}s–{en:.2f}s, {dur:.2f}s); likely intentional fade/lead."
        elif dur >= 2.0 or (duration_sec > 0 and dur / duration_sec >= 0.4):
            sev = "warning"
            code = "LONG_BLACK_INTERVAL"
            msg = f"Extended black-frame interval detected ({st:.2f}s–{en:.2f}s, {dur:.2f}s)."
        else:
            sev = "info"
            code = "BLACK_INTERVAL"
            msg = f"Black-frame interval detected ({st:.2f}s–{en:.2f}s, {dur:.2f}s)."
        findings.append(
            QAFinding(
                id=str(uuid.uuid4()),
                category="visual_quality",
                severity=sev,  # type: ignore[arg-type]
                code=code,
                message=msg,
                start_ms=int(round(st * 1000)),
                end_ms=int(round(en * 1000)),
                recommended_action="Verify whether this black section is intentional (fade/gap)." if sev == "warning" else None,
            )
        )
    return findings

