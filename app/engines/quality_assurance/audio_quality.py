"""Audio quality checks: ebur128 loudness, true-peak clipping & silencedetect."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

from app.engines.quality_assurance.models import QAFinding, QAThresholds

_LUFS = re.compile(r"I:\s*(-?[0-9]+(?:\.[0-9]+)?)\s*LUFS")
_PEAK = re.compile(r"Peak:\s*(-?[0-9]+(?:\.[0-9]+)?)\s*dBFS")
_SIL_START = re.compile(r"silence_start:\s*([0-9.]+)")
_SIL_END = re.compile(r"silence_end:\s*([0-9.]+)\s*\|\s*silence_duration:\s*([0-9.]+)")


def check_audio_quality(
    file_path: Path,
    has_audio: bool,
    thresholds: QAThresholds,
    timeout_sec: int = 120,
) -> tuple[list[QAFinding], dict[str, float | None]]:
    if not has_audio:
        return [], {"integrated_lufs": None, "true_peak_dbfs": None}

    ffmpeg = os.environ.get("FRAMELAB_FFMPEG_PATH") or shutil.which("ffmpeg") or "ffmpeg"
    findings: list[QAFinding] = []

    p_lufs = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostats", "-i", str(file_path), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True, text=True, timeout=timeout_sec,
    )
    lufs_m = _LUFS.findall(p_lufs.stderr or "")
    peak_m = _PEAK.findall(p_lufs.stderr or "")
    lufs = float(lufs_m[-1]) if lufs_m else None
    peak = float(peak_m[-1]) if peak_m else None
    if lufs is not None and lufs <= -70.0:
        lufs = None
    if peak is not None and peak <= -99.0:
        peak = None

    if peak is not None and peak >= -0.1:
        findings.append(
            QAFinding(
                id=str(uuid.uuid4()),
                category="audio_quality",
                severity="warning",
                code="AUDIO_CLIPPING_RISK",
                message=f"True peak reached {peak:.2f} dBFS (near/at digital clipping).",
                recommended_action="Apply limiting or lower clip volume before final delivery.",
            )
        )

    p_sil = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-nostats", "-i", str(file_path), "-vn",
            "-af", f"silencedetect=noise={thresholds.silence_threshold_db}dB:d={thresholds.silence_min_duration_sec}",
            "-f", "null", "-",
        ],
        capture_output=True, text=True, timeout=timeout_sec,
    )
    cur_start: float | None = None
    for line in (p_sil.stderr or "").splitlines():
        ms = _SIL_START.search(line)
        if ms:
            cur_start = float(ms.group(1))
            continue
        me = _SIL_END.search(line)
        if me:
            en = float(me.group(1))
            dur = float(me.group(2))
            st = cur_start if cur_start is not None else max(0.0, en - dur)
            findings.append(
                QAFinding(
                    id=str(uuid.uuid4()),
                    category="audio_quality",
                    severity="warning",
                    code="EXTENDED_SILENCE",
                    message=f"Extended silent audio interval ({st:.2f}s–{en:.2f}s, {dur:.2f}s).",
                    start_ms=int(round(st * 1000)),
                    end_ms=int(round(en * 1000)),
                    recommended_action="Check if silence is intentional or trim gap.",
                )
            )
            cur_start = None

    return findings, {"integrated_lufs": lufs, "true_peak_dbfs": peak}

