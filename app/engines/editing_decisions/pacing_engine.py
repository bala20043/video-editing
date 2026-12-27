"""Pacing target calculator driven by user objective and optional Phase 3 reference profile."""

from __future__ import annotations

from app.engines.editing_decisions.models import EditingStyleObjective, PacingRecommendation
from app.engines.reference_intel.models import ReferenceStyleProfile


def recommend_pacing(
    objective: EditingStyleObjective,
    reference_profile: ReferenceStyleProfile | None = None,
) -> PacingRecommendation:
    if reference_profile and objective in ("reference_matched", "balanced"):
        avg = reference_profile.scene_statistics.average_scene_duration_sec
        return PacingRecommendation(
            target_pace=reference_profile.editing_pace.classification,
            target_avg_shot_sec=avg,
            rationale=(
                f"Matched target pace '{reference_profile.editing_pace.classification}' from reference profile "
                f"'{reference_profile.profile_name}'."
            ),
        )

    if objective == "fast_paced":
        return PacingRecommendation(
            target_pace="fast",
            target_avg_shot_sec=1.8,
            rationale="Fast-paced instruction favours crisp shots around 1.5–2.2s.",
        )
    if objective == "cinematic":
        return PacingRecommendation(
            target_pace="slow",
            target_avg_shot_sec=4.5,
            rationale="Cinematic instruction favours longer, deliberate shots around 3.5–5.5s.",
        )
    if objective == "documentary":
        return PacingRecommendation(
            target_pace="moderate",
            target_avg_shot_sec=3.5,
            rationale="Documentary instruction favours balanced 2.5–4.5s shots for clear storytelling.",
        )
    return PacingRecommendation(
        target_pace="moderate",
        target_avg_shot_sec=3.0,
        rationale="Balanced pacing default (around 2.5–3.5s per shot).",
    )

