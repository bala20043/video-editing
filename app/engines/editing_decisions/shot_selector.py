"""Rule-based shot scoring, selection, rejection & duplicate-avoidance."""

from __future__ import annotations

from app.engines.editing_decisions.models import EditingStyleObjective, RejectedShotDecision
from app.engines.footage_intel.models import FootageAnalysisProfile, ShotInfo


def select_and_reject_shots(
    footage_profile: FootageAnalysisProfile,
    objective: EditingStyleObjective,
    prefer_best_first: bool = False,
) -> tuple[list[tuple[ShotInfo, float, str, bool]], list[RejectedShotDecision]]:
    """Score shots from real analysis metrics; reject poor/duplicate shots with honest reasons."""
    redundant_assets: set[str] = set()
    for dup in footage_profile.duplicates:
        if dup.match_type == "exact_duplicate":
            redundant_assets.add(dup.asset_id_b)

    selected: list[tuple[ShotInfo, float, str, bool]] = []
    rejected: list[RejectedShotDecision] = []

    for shot in footage_profile.shots:
        # Exact duplicate clip avoidance
        if shot.asset_id in redundant_assets:
            rejected.append(
                RejectedShotDecision(
                    shot_id=shot.shot_id,
                    asset_id=shot.asset_id,
                    reason=f"Shot {shot.index:02d} skipped because its source file is an exact SHA-256 duplicate.",
                    issues=["exact_duplicate"],
                )
            )
            continue

        # Reject ultra-short flash frames (<0.25s)
        if shot.duration_sec < 0.25:
            rejected.append(
                RejectedShotDecision(
                    shot_id=shot.shot_id,
                    asset_id=shot.asset_id,
                    reason=f"Shot {shot.index:02d} rejected because duration ({shot.duration_sec:.2f}s) is too short to be usable.",
                    issues=["too_short"],
                )
            )
            continue

        # Reject severely under/overexposed shots
        if "possible_underexposure" in shot.issues or "possible_overexposure" in shot.issues:
            rejected.append(
                RejectedShotDecision(
                    shot_id=shot.shot_id,
                    asset_id=shot.asset_id,
                    reason=f"Shot {shot.index:02d} avoided due to exposure issues ({', '.join(shot.issues)}).",
                    issues=list(shot.issues),
                )
            )
            continue

        # Heuristic quality score [0.0..1.0]
        score = 0.55
        reasons: list[str] = []
        uncertain = False

        if shot.quality_flag == "good":
            score += 0.25
            reasons.append("good measured brightness/contrast")
        elif shot.quality_flag == "acceptable":
            score += 0.05
            reasons.append("acceptable quality with minor warning")
        else:
            uncertain = True
            reasons.append("quality metrics are uncertain")

        if objective == "cinematic":
            if shot.length_category in ("medium", "long"):
                score += 0.1
                reasons.append("steady duration suits cinematic pacing")
        elif objective == "fast_paced":
            if shot.motion_category in ("moderate", "high"):
                score += 0.15
                reasons.append("higher motion fits fast-paced rhythm")
            elif shot.length_category == "short":
                score += 0.1
                reasons.append("short shot supports brisk cuts")
        elif objective == "documentary":
            if shot.motion_category in ("static", "low"):
                score += 0.12
                reasons.append("stable framing suits documentary clarity")

        if "possible_blur" in shot.issues:
            score -= 0.15
            reasons.append("flagged for possible softness/blur")
            uncertain = True

        score = round(max(0.1, min(0.98, score)), 3)
        reason_text = f"Shot {shot.index:02d} selected because it has {', '.join(reasons)}."
        selected.append((shot, score, reason_text, uncertain))

    if prefer_best_first:
        selected.sort(key=lambda item: item[1], reverse=True)

    return selected, rejected

