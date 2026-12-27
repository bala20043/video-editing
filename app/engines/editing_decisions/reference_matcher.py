"""Match editing decisions to a Phase 3 ReferenceStyleProfile honestly."""

from __future__ import annotations

from app.engines.editing_decisions.models import ReferenceMatchResult
from app.engines.reference_intel.models import ReferenceStyleProfile


def match_reference_style(
    reference_profile: ReferenceStyleProfile | None,
    use_reference_color: bool = False,
) -> ReferenceMatchResult:
    if not reference_profile:
        return ReferenceMatchResult(
            reference_profile_used=False,
            notes=["No reference style profile was supplied; editing decisions rely solely on raw footage and user instructions."],
        )

    cp = reference_profile.colour_profile
    tp = reference_profile.transition_profile
    ep = reference_profile.editing_pace
    notes: list[str] = []

    color_dir = (
        f"Aim for {cp.warm_cool_tendency} tone (brightness≈{cp.average_brightness}, contrast≈{cp.contrast_estimate})."
        if cp.average_brightness is not None
        else f"Aim for {cp.warm_cool_tendency} tendency."
    )
    if use_reference_color:
        notes.append("User explicitly requested applying the reference video's colour direction.")
    if cp.dominant_palette:
        hexes = ", ".join(c.hex for c in cp.dominant_palette[:3])
        notes.append(f"Reference dominant palette anchors: {hexes}.")

    pace_dir = f"Reference pace is '{ep.classification}' ({ep.cuts_per_minute:.1f} cuts/min)."
    trans_dir = (
        f"Prefer '{tp.dominant_transition}' transitions "
        f"(hard_cuts={tp.abrupt_cut_count}, dissolves={tp.dissolve_candidate_count}, fade_in={tp.fade_in_detected}, fade_out={tp.fade_out_detected})."
    )
    audio_dir = (
        f"Target loudness ≈ {reference_profile.audio_profile.integrated_loudness_lufs} LUFS"
        if reference_profile.audio_profile.has_audio and reference_profile.audio_profile.integrated_loudness_lufs is not None
        else "Reference audio loudness unavailable."
    )

    return ReferenceMatchResult(
        reference_profile_used=True,
        reference_profile_id=reference_profile.profile_id,
        colour_direction=color_dir,
        pace_direction=pace_dir,
        transition_direction=trans_dir,
        audio_direction=audio_dir,
        notes=notes,
    )

