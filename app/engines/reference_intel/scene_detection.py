"""FFmpeg scene-cut detection, scene duration statistics, and editing pace classification."""

from __future__ import annotations

import os
import re
import shutil
import statistics
import subprocess
from pathlib import Path
from typing import Callable

from app.engines.reference_intel.models import EditingPace, PaceThresholds, SceneStatistics

_SCDET_RE = re.compile(r"lavfi\.scd\.score:\s*([0-9.]+),\s*lavfi\.scd\.time:\s*([0-9.]+)")
_DEFAULT_MIN_CUT_GAP_SEC = 0.25


def classify_pace(avg_scene_duration_sec: float | None, thresholds: PaceThresholds) -> str:
    if avg_scene_duration_sec is None or avg_scene_duration_sec <= 0:
        return "slow"
    if avg_scene_duration_sec <= thresholds.very_fast_max_sec:
        return "very_fast"
    if avg_scene_duration_sec <= thresholds.fast_max_sec:
        return "fast"
    if avg_scene_duration_sec <= thresholds.moderate_max_sec:
        return "moderate"
    return "slow"


def compute_scene_statistics(
    cut_timestamps: list[float],
    duration_sec: float,
    threshold: float = 10.0,
    thresholds: PaceThresholds | None = None,
) -> tuple[SceneStatistics, EditingPace]:
    """Compute scene duration statistics and pace classification from cut timestamps."""
    pace_thresholds = thresholds or PaceThresholds()
    cleaned_cuts: list[float] = []
    for ts in sorted(cut_timestamps):
        if ts <= 0.05 or (duration_sec > 0 and ts >= duration_sec - 0.05):
            continue
        if cleaned_cuts and (ts - cleaned_cuts[-1]) < _DEFAULT_MIN_CUT_GAP_SEC:
            continue
        cleaned_cuts.append(round(float(ts), 3))

    if duration_sec <= 0:
        stats = SceneStatistics(
            cut_timestamps=cleaned_cuts,
            total_cuts=len(cleaned_cuts),
            total_scenes=len(cleaned_cuts) + 1 if cleaned_cuts else 0,
            scene_detect_threshold=threshold,
        )
        pace = EditingPace(
            classification="slow",
            cuts_per_minute=0.0,
            thresholds=pace_thresholds,
            confidence=0.2,
            notes="Video duration unavailable; pace confidence is low.",
        )
        return stats, pace

    boundaries = [0.0, *cleaned_cuts, duration_sec]
    scene_durations = [
        round(boundaries[i + 1] - boundaries[i], 3)
        for i in range(len(boundaries) - 1)
        if (boundaries[i + 1] - boundaries[i]) > 0
    ]

    avg_dur = round(sum(scene_durations) / len(scene_durations), 3) if scene_durations else None
    med_dur = round(float(statistics.median(scene_durations)), 3) if scene_durations else None
    min_dur = round(min(scene_durations), 3) if scene_durations else None
    max_dur = round(max(scene_durations), 3) if scene_durations else None
    cuts_per_min = round((len(cleaned_cuts) / duration_sec) * 60.0, 2) if duration_sec > 0 else 0.0

    stats = SceneStatistics(
        cut_timestamps=cleaned_cuts,
        total_cuts=len(cleaned_cuts),
        total_scenes=len(scene_durations),
        average_scene_duration_sec=avg_dur,
        median_scene_duration_sec=med_dur,
        shortest_scene_duration_sec=min_dur,
        longest_scene_duration_sec=max_dur,
        cuts_per_minute=cuts_per_min,
        scene_detect_threshold=threshold,
    )

    pace_class = classify_pace(avg_dur, pace_thresholds)
    if duration_sec < 2.0:
        conf = 0.45
        note = "Very short reference clip; editing pace estimate has limited statistical evidence."
    elif not cleaned_cuts:
        conf = 0.75
        note = "No hard scene cuts exceeded scdet threshold; treated as a single continuous shot."
    else:
        conf = 0.85
        note = f"Measured {len(cleaned_cuts)} cut(s) across {duration_sec:.2f}s using FFmpeg scdet."

    pace = EditingPace(
        classification=pace_class,  # type: ignore[arg-type]
        cuts_per_minute=cuts_per_min,
        thresholds=pace_thresholds,
        confidence=conf,
        notes=note,
    )
    return stats, pace


def detect_scenes(
    video_path: Path,
    duration_sec: float,
    threshold: float = 10.0,
    thresholds: PaceThresholds | None = None,
    timeout_sec: int = 120,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[SceneStatistics, EditingPace, list[dict[str, float]]]:
    """Run FFmpeg `scdet` on a downscaled stream to detect scene cuts without loading video into RAM."""
    if cancel_check and cancel_check():
        raise InterruptedError("Cancelled during scene detection.")

    ffmpeg = os.environ.get("FRAMELAB_FFMPEG_PATH") or shutil.which("ffmpeg") or "ffmpeg"
    # Downscale to 320px wide before scdet to keep CPU & RAM footprint minimal
    vf = f"scale=320:-2:flags=fast_bilinear,scdet=threshold={threshold}:sc_pass=1"
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-nostats",
        "-i", str(video_path),
        "-an",
        "-vf", vf,
        "-f", "null",
        "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
    except FileNotFoundError as exc:
        raise RuntimeError("ffmpeg executable not found in PATH.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Scene detection timed out after {timeout_sec}s.") from exc

    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg scene detection failed: {proc.stderr[-300:]}")

    raw_events: list[dict[str, float]] = []
    cut_times: list[float] = []
    for line in (proc.stderr or "").splitlines():
        m = _SCDET_RE.search(line)
        if m:
            score = float(m.group(1))
            ts = float(m.group(2))
            raw_events.append({"score": round(score, 3), "time": round(ts, 3)})
            cut_times.append(ts)

    stats, pace = compute_scene_statistics(cut_times, duration_sec, threshold=threshold, thresholds=thresholds)
    return stats, pace, raw_events

