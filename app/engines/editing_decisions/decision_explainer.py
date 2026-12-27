"""Human-readable explanations for EditingDecisionPlan outputs."""

from __future__ import annotations

from app.engines.editing_decisions.models import EditingDecisionPlan


def build_explanations(plan: EditingDecisionPlan) -> list[str]:
    explanations: list[str] = [
        f"Objective interpreted as '{plan.editing_objective}' from instruction: \"{plan.user_instruction}\".",
        f"Selected {len(plan.selected_shots)} shot(s) and rejected {len(plan.rejected_shots)} shot(s).",
    ]
    if plan.pacing_recommendation.target_avg_shot_sec is not None:
        explanations.append(
            f"Target pace: '{plan.pacing_recommendation.target_pace}' "
            f"(~{plan.pacing_recommendation.target_avg_shot_sec:.2f}s/shot, "
            f"estimated total {plan.pacing_recommendation.estimated_total_duration_sec:.2f}s)."
        )
    if plan.style_matching.reference_profile_used:
        explanations.append(f"Matched against reference profile '{plan.style_matching.reference_profile_id}'.")
    else:
        explanations.append("No reference profile applied; decisions derived from footage analysis and instructions.")
    if plan.audio_recommendation.remove_silence_recommended:
        explanations.append(
            f"Recommended trimming {plan.audio_recommendation.silence_intervals_flagged} silence interval(s)."
        )
    explanations.append("Plan only: original footage has NOT been modified, trimmed, or rendered.")
    return explanations

