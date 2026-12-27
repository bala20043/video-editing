"""Transition evidence analysis (hard cuts, fade-in/out, dissolve candidates, honest uncertainty)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from app.engines.reference_intel.models import TransitionCandidate, TransitionProfile


def _frame_luma_mean(path: Path) -> float:
    with Image.open(path) as im:
        gray = np.asarray(im.convert("L"), dtype=np.float32) / 255.0
    return float(np.mean(gray))


def _frame_mean_abs_diff(path_a: Path, path_b: Path) -> float:
    with Image.open(path_a) as ia, Image.open(path_b) as ib:
        a = np.asarray(ia.convert("L"), dtype=np.float32) / 255.0
        b = np.asarray(ib.convert("L"), dtype=np.float32) / 255.0
    if a.shape != b.shape:
        with Image.open(path_b) as ib:
            b = np.asarray(ib.convert("L").resize((a.shape[1], a.shape[0])), dtype=np.float32) / 255.0
    return float(np.mean(np.abs(b - a)))


def analyze_transitions(
    sampled_frames: list[tuple[float, Path]],
    cut_timestamps: list[float],
    scdet_events: list[dict[str, float]] | None = None,
) -> TransitionProfile:
    """Estimate abrupt cuts, fade-in/fade-out evidence, and dissolve candidates.

    Uncertain transitions are explicitly labeled `unknown` with a confidence score.
    """
    candidates: list[TransitionCandidate] = []
    abrupt_count = 0
    fade_in = False
    fade_out = False
    dissolve_count = 0
    unknown_count = 0

    event_by_time = {round(e["time"], 2): e["score"] for e in (scdet_events or [])}
    for ts in cut_timestamps:
        # Match nearest scdet score if available
        score = None
        for k, v in event_by_time.items():
            if abs(k - ts) <= 0.3:
                score = v
                break
        if score is not None and score >= 14.0:
            abrupt_count += 1
            candidates.append(
                TransitionCandidate(
                    timestamp_sec=round(ts, 3),
                    transition_type="hard_cut",
                    confidence=round(min(0.95, 0.55 + (score / 100.0)), 3),
                    evidence=f"High FFmpeg scdet score ({score:.1f}).",
                )
            )
        else:
            unknown_count += 1
            candidates.append(
                TransitionCandidate(
                    timestamp_sec=round(ts, 3),
                    transition_type="unknown",
                    confidence=0.4,
                    evidence="Scene change detected near threshold; could be a hard cut or fast transition.",
                )
            )

    if len(sampled_frames) >= 2:
        lumas = [(ts, _frame_luma_mean(fp)) for ts, fp in sampled_frames]
        # Fade-in check: dark start transitioning to brighter frame
        if lumas[0][1] <= 0.12 and (lumas[1][1] - lumas[0][1]) >= 0.15:
            fade_in = True
            candidates.append(
                TransitionCandidate(
                    timestamp_sec=round(lumas[0][0], 3),
                    transition_type="fade_in",
                    confidence=0.68,
                    evidence=f"Mean luma rose from {lumas[0][1]:.2f} to {lumas[1][1]:.2f} at opening.",
                )
            )
        # Fade-out check: brighter penultimate frame dropping to dark end
        if lumas[-1][1] <= 0.12 and (lumas[-2][1] - lumas[-1][1]) >= 0.15:
            fade_out = True
            candidates.append(
                TransitionCandidate(
                    timestamp_sec=round(lumas[-1][0], 3),
                    transition_type="fade_out",
                    confidence=0.68,
                    evidence=f"Mean luma dropped from {lumas[-2][1]:.2f} to {lumas[-1][1]:.2f} at ending.",
                )
            )

        # Dissolve candidate check on non-cut consecutive sampled pairs with moderate gradual diff
        for i in range(len(sampled_frames) - 1):
            t0, p0 = sampled_frames[i]
            t1, p1 = sampled_frames[i + 1]
            has_cut_between = any(t0 <= ct <= t1 for ct in cut_timestamps)
            if has_cut_between:
                continue
            diff = _frame_mean_abs_diff(p0, p1)
            if 0.16 <= diff <= 0.36:
                dissolve_count += 1
                candidates.append(
                    TransitionCandidate(
                        timestamp_sec=round((t0 + t1) / 2.0, 3),
                        transition_type="dissolve_candidate",
                        confidence=0.35,
                        evidence=(
                            f"Moderate frame difference ({diff:.2f}) between {t0:.2f}s and {t1:.2f}s "
                            "without a hard cut; could be dissolve or camera pan."
                        ),
                    )
                )

    candidates.sort(key=lambda c: c.timestamp_sec)

    if abrupt_count > 0 and abrupt_count >= dissolve_count:
        dominant = "hard_cut"
    elif dissolve_count > abrupt_count and dissolve_count > 0:
        dominant = "dissolve_candidate"
    elif fade_in:
        dominant = "fade_in"
    elif fade_out:
        dominant = "fade_out"
    else:
        dominant = "unknown"

    note = (
        "Transition detection uses FFmpeg scdet scores and sampled frame luminance/difference heuristics. "
        "Stylized wipes, zooms, and subtle dissolves cannot be reliably distinguished without dense optical flow."
    )
    return TransitionProfile(
        abrupt_cut_count=abrupt_count,
        fade_in_detected=fade_in,
        fade_out_detected=fade_out,
        dissolve_candidate_count=dissolve_count,
        unknown_count=unknown_count,
        dominant_transition=dominant,  # type: ignore[arg-type]
        candidates=candidates[:30],
        notes=note,
    )

