"""Lightweight footage quality analysis (exposure, blur, black/frozen frames, stability)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image

from app.engines.footage_intel.models import QualityAnalysis, TimeInterval

_BLACK_RE = re.compile(r"black_start:([0-9.]+)\s+black_end:([0-9.]+)\s+black_duration:([0-9.]+)")
_FREEZE_START_RE = re.compile(r"freeze_start:\s*([0-9.]+)")
_FREEZE_END_RE = re.compile(r"freeze_end:\s*([0-9.]+)")
_FREEZE_DUR_RE = re.compile(r"freeze_duration:\s*([0-9.]+)")


def _laplacian_variance(gray: np.ndarray) -> float:
    """Fast 2D discrete Laplacian variance blur indicator (NumPy only, no OpenCV)."""
    if gray.shape[0] < 3 or gray.shape[1] < 3:
        return 0.0
    lap = (
        -4.0 * gray[1:-1, 1:-1]
        + gray[:-2, 1:-1]
        + gray[2:, 1:-1]
        + gray[1:-1, :-2]
        + gray[1:-1, 2:]
    )
    return float(np.var(lap))


def _detect_black_and_freeze(
    video_path: Path,
    duration_sec: float,
    timeout_sec: int = 90,
) -> tuple[list[TimeInterval], list[TimeInterval]]:
    ffmpeg = os.environ.get("FRAMELAB_FFMPEG_PATH") or shutil.which("ffmpeg") or "ffmpeg"
    vf = "scale=160:-2:flags=fast_bilinear,blackdetect=d=0.3:pix_th=0.08,freezedetect=n=-55dB:d=0.6"
    cmd = [ffmpeg, "-hide_banner", "-nostats", "-i", str(video_path), "-an", "-vf", vf, "-f", "null", "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return [], []

    stderr = proc.stderr or ""
    blacks: list[TimeInterval] = []
    for m in _BLACK_RE.finditer(stderr):
        blacks.append(
            TimeInterval(
                start_sec=round(float(m.group(1)), 3),
                end_sec=round(float(m.group(2)), 3),
                duration_sec=round(float(m.group(3)), 3),
            )
        )

    freezes: list[TimeInterval] = []
    f_start: float | None = None
    f_end: float | None = None
    for line in stderr.splitlines():
        ms = _FREEZE_START_RE.search(line)
        if ms:
            f_start = float(ms.group(1))
            continue
        me = _FREEZE_END_RE.search(line)
        if me:
            f_end = float(me.group(1))
            continue
        md = _FREEZE_DUR_RE.search(line)
        if md and f_start is not None:
            dur = float(md.group(1))
            end_t = f_end if f_end is not None else (f_start + dur)
            freezes.append(
                TimeInterval(start_sec=round(f_start, 3), end_sec=round(end_t, 3), duration_sec=round(dur, 3))
            )
            f_start = None
            f_end = None
    if f_start is not None and duration_sec > f_start + 0.5:
        freezes.append(
            TimeInterval(
                start_sec=round(f_start, 3),
                end_sec=round(duration_sec, 3),
                duration_sec=round(duration_sec - f_start, 3),
            )
        )
    return blacks[:40], freezes[:40]


def analyze_quality(
    asset_id: str,
    video_path: Path,
    duration_sec: float,
    sampled_frames: list[tuple[float, Path]],
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[QualityAnalysis, list[dict[str, float]]]:
    """Compute brightness, contrast, exposure, blur, black/freeze intervals & stability score."""
    if cancel_check and cancel_check():
        raise InterruptedError("Cancelled during quality analysis.")

    blacks, freezes = _detect_black_and_freeze(video_path, duration_sec)
    if not sampled_frames:
        return (
            QualityAnalysis(
                asset_id=asset_id,
                black_intervals=blacks,
                frozen_intervals=freezes,
                overall_quality="uncertain",
                confidence=0.2,
            ),
            [],
        )

    per_frame: list[dict[str, float]] = []
    brightnesses: list[float] = []
    contrasts: list[float] = []
    blurs: list[float] = []
    exp_bad = 0
    over_cnt = 0
    under_cnt = 0
    prev_gray: np.ndarray | None = None
    diffs: list[float] = []

    for ts, fp in sampled_frames:
        with Image.open(fp) as im:
            gray = np.asarray(im.convert("L"), dtype=np.float32) / 255.0
        b = float(np.mean(gray))
        c = min(1.0, float(np.std(gray)) * 2.0)
        # Scale up to [0..255] for more readable Laplacian variance magnitudes
        bv = _laplacian_variance(gray * 255.0)
        brightnesses.append(b)
        contrasts.append(c)
        blurs.append(bv)

        if b > 0.88:
            over_cnt += 1
            exp_bad += 1
        elif b < 0.12:
            under_cnt += 1
            exp_bad += 1

        if prev_gray is not None and prev_gray.shape == gray.shape:
            diffs.append(float(np.mean(np.abs(gray - prev_gray))))
        prev_gray = gray

        per_frame.append({
            "time": ts,
            "brightness": round(b, 4),
            "contrast": round(c, 4),
            "blur_score": round(bv, 2),
        })

    n = len(sampled_frames)
    avg_b = round(float(np.mean(brightnesses)), 4)
    avg_c = round(float(np.mean(contrasts)), 4)
    mean_blur = round(float(np.mean(blurs)), 2)
    exp_ratio = round(exp_bad / n, 4)
    poss_over = (over_cnt / n) >= 0.35
    poss_under = (under_cnt / n) >= 0.35
    # Low Laplacian variance (< 25 on 0-255 scale) only flags soft/solid frames heuristically
    blur_warn = mean_blur < 25.0 and avg_c > 0.12

    stability = round(max(0.0, min(1.0, 1.0 - float(np.mean(diffs)) * 1.5)), 3) if diffs else 0.7

    black_dur = sum(x.duration_sec for x in blacks)
    black_ratio = (black_dur / duration_sec) if duration_sec > 0 else 0.0

    if black_ratio > 0.5 or exp_ratio > 0.7:
        overall = "poor"
    elif poss_over or poss_under or blur_warn or black_ratio > 0.15:
        overall = "acceptable"
    else:
        overall = "good"

    return (
        QualityAnalysis(
            asset_id=asset_id,
            sampled_frame_count=n,
            average_brightness=avg_b,
            average_contrast=avg_c,
            blur_variance_mean=mean_blur,
            blur_warning=blur_warn,
            possible_overexposure=poss_over,
            possible_underexposure=poss_under,
            exposure_issue_ratio=exp_ratio,
            black_intervals=blacks,
            frozen_intervals=freezes,
            stability_score=stability,
            overall_quality=overall,  # type: ignore[arg-type]
            confidence=0.72 if n >= 4 else 0.45,
        ),
        per_frame,
    )

