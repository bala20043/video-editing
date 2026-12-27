"""Story structure assignment (opening, body, transition, ending) and suggested durations."""

from __future__ import annotations

from app.engines.editing_decisions.models import PacingRecommendation, SelectedShotDecision
from app.engines.footage_intel.models import ShotInfo


def structure_shots(
    scored_shots: list[tuple[ShotInfo, float, str, bool]],
    pacing: PacingRecommendation,
    dominant_transition: str = "hard_cut",
    engaging_opening: bool = False,
) -> tuple[list[SelectedShotDecision], float]:
    """Order selected shots into opening/body/transition/ending roles with target durations."""
    if not scored_shots:
        return [], 0.0

    ordered = list(scored_shots)
    if engaging_opening and len(ordered) > 1:
        # Promote highest-scoring shot to opening hook
        best_idx = max(range(len(ordered)), key=lambda i: ordered[i][1])
        if best_idx != 0:
            best = ordered.pop(best_idx)
            ordered.insert(0, best)

    n = len(ordered)
    target = pacing.target_avg_shot_sec or 3.0
    decisions: list[SelectedShotDecision] = []
    total_dur = 0.0

    for idx, (shot, score, reason, uncertain) in enumerate(ordered):
        if idx == 0:
            role = "opening"
            tr = "fade_in" if dominant_transition == "fade_in" else "hard_cut"
        elif idx == n - 1:
            role = "ending"
            tr = "fade_out" if dominant_transition == "fade_out" else dominant_transition
        elif n >= 4 and idx == n // 2:
            role = "transition"
            tr = dominant_transition
        else:
            role = "body"
            tr = dominant_transition

        suggested_dur = round(min(shot.duration_sec, max(0.5, target)), 3) if shot.duration_sec > 0 else 0.0
        total_dur += suggested_dur

        decisions.append(
            SelectedShotDecision(
                order_index=idx + 1,
                shot_id=shot.shot_id,
                asset_id=shot.asset_id,
                source_start_sec=shot.start_sec,
                source_end_sec=shot.end_sec,
                suggested_duration_sec=suggested_dur,
                story_role=role,  # type: ignore[arg-type]
                quality_flag=shot.quality_flag,
                score=score,
                reason=reason,
                suggested_transition_in=tr,
                uncertain=uncertain,
            )
        )

    return decisions, round(total_dur, 3)

