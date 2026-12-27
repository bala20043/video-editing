"""Lightweight motion-intensity analysis between sampled low-resolution frames."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from app.engines.reference_intel.models import MotionProfile, MotionSegment

_STATIC_MAX = 0.025
_LOW_MAX = 0.08
_MOD_MAX = 0.18


def _categorize_motion(intensity: float) -> str:
    if intensity <= _STATIC_MAX:
        return "static"
    if intensity <= _LOW_MAX:
        return "low"
    if intensity <= _MOD_MAX:
        return "moderate"
    return "high"


def analyze_motion(sampled_frames: list[tuple[float, Path]]) -> MotionProfile:
    """Measure mean absolute grayscale pixel difference between consecutive sampled frames."""
    if len(sampled_frames) < 2:
        return MotionProfile(
            sampled_pair_count=0,
            notes="At least two sampled frames are required to estimate motion intensity.",
        )

    segments: list[MotionSegment] = []
    intensities: list[float] = []

    for i in range(len(sampled_frames) - 1):
        t0, p0 = sampled_frames[i]
        t1, p1 = sampled_frames[i + 1]
        with Image.open(p0) as ia, Image.open(p1) as ib:
            # Resize to compact 160x90 grayscale for fast low-RAM diff
            a = np.asarray(ia.convert("L").resize((160, 90)), dtype=np.float32) / 255.0
            b = np.asarray(ib.convert("L").resize((160, 90)), dtype=np.float32) / 255.0

        diff = float(np.mean(np.abs(b - a)))
        intensity = round(min(1.0, diff), 4)
        intensities.append(intensity)
        segments.append(
            MotionSegment(
                start_sec=round(t0, 3),
                end_sec=round(t1, 3),
                mean_intensity=intensity,
                category=_categorize_motion(intensity),  # type: ignore[arg-type]
            )
        )

    static_count = sum(1 for s in segments if s.category == "static")
    high_count = sum(1 for s in segments if s.category == "high")
    n = len(segments)

    return MotionProfile(
        sampled_pair_count=n,
        average_motion_intensity=round(float(np.mean(intensities)), 4),
        peak_motion_intensity=round(float(np.max(intensities)), 4),
        static_section_ratio=round(static_count / n, 4),
        high_motion_section_ratio=round(high_count / n, 4),
        segments=segments,
        notes="Motion intensity measured from mean absolute difference of 160x90 grayscale sampled frame pairs.",
    )

