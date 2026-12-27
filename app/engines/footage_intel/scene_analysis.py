"""Scene & shot segmentation reusing Phase 3 FFmpeg scdet detection."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from app.engines.footage_intel.models import FootageSceneSummary, ShotInfo
from app.engines.reference_intel.scene_detection import detect_scenes


def _length_category(dur: float) -> str:
    if dur < 2.0:
        return "short"
    if dur <= 6.0:
        return "medium"
    return "long"


def analyze_footage_scenes(
    asset_id: str,
    video_path: Path,
    duration_sec: float,
    scene_threshold: float = 10.0,
    timeout_sec: int = 120,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[FootageSceneSummary, list[ShotInfo]]:
    """Detect scene boundaries and build initial shot descriptors."""
    stats, _pace, _events = detect_scenes(
        video_path=video_path,
        duration_sec=duration_sec,
        threshold=scene_threshold,
        timeout_sec=timeout_sec,
        cancel_check=cancel_check,
    )

    boundaries = [0.0, *stats.cut_timestamps]
    if duration_sec > 0:
        boundaries.append(duration_sec)
    elif len(boundaries) == 1:
        boundaries.append(0.0)

    shots: list[ShotInfo] = []
    for idx in range(len(boundaries) - 1):
        s_t = round(boundaries[idx], 3)
        e_t = round(boundaries[idx + 1], 3)
        dur = round(max(0.0, e_t - s_t), 3)
        if dur <= 0.0 and len(boundaries) > 2:
            continue
        shots.append(
            ShotInfo(
                shot_id=f"{asset_id[:8]}_shot_{idx + 1:02d}",
                asset_id=asset_id,
                index=idx + 1,
                start_sec=s_t,
                end_sec=e_t,
                duration_sec=dur,
                length_category=_length_category(dur),  # type: ignore[arg-type]
                confidence=0.8 if duration_sec >= 1.5 else 0.5,
            )
        )

    summary = FootageSceneSummary(
        asset_id=asset_id,
        total_cuts=stats.total_cuts,
        total_shots=len(shots),
        cut_timestamps=stats.cut_timestamps,
        average_shot_duration_sec=stats.average_scene_duration_sec,
        shortest_shot_duration_sec=stats.shortest_scene_duration_sec,
        longest_shot_duration_sec=stats.longest_scene_duration_sec,
        notes=(
            "Reuses Phase 3 FFmpeg scdet scene detection. Camera pan/tilt/zoom direction "
            "cannot be reliably distinguished from frame differences alone."
        ),
    )
    return summary, shots

