"""Audio arrangement recommendations based on raw footage & optional reference audio profile."""

from __future__ import annotations

from app.engines.editing_decisions.models import AudioRecommendation
from app.engines.footage_intel.models import FootageAnalysisProfile
from app.engines.reference_intel.models import ReferenceStyleProfile


def recommend_audio(
    footage_profile: FootageAnalysisProfile,
    reference_profile: ReferenceStyleProfile | None = None,
    remove_silence_requested: bool = False,
) -> AudioRecommendation:
    total_sil = sum(len(a.silence_intervals) for a in footage_profile.audio_analyses if a.has_audio)
    clipping = any(a.clipping_detected for a in footage_profile.audio_analyses if a.has_audio)
    has_any_audio = any(a.has_audio for a in footage_profile.audio_analyses)
    notes: list[str] = []

    target_lufs = -16.0
    bpm_target = None
    if reference_profile and reference_profile.audio_profile.has_audio:
        if reference_profile.audio_profile.integrated_loudness_lufs is not None:
            target_lufs = reference_profile.audio_profile.integrated_loudness_lufs
            notes.append(f"Target integrated loudness matched to reference ({target_lufs:.1f} LUFS).")
        if reference_profile.audio_profile.estimated_bpm is not None:
            bpm_target = reference_profile.audio_profile.estimated_bpm
            notes.append(f"Suggested music BPM target from reference: {bpm_target:.1f} BPM.")
    elif has_any_audio:
        notes.append("Default web delivery loudness target: -16.0 LUFS.")
    else:
        target_lufs = None
        notes.append("No audio stream detected in raw footage; consider adding narration or music later.")

    if clipping:
        notes.append("Peak clipping warning detected in raw footage audio; apply gentle limiting before export.")
    if total_sil > 0 and remove_silence_requested:
        notes.append(f"Flagged {total_sil} silence interval(s) for trimming during edit application.")
    elif total_sil > 0:
        notes.append(f"Detected {total_sil} silence interval(s) available for optional trimming.")

    return AudioRecommendation(
        target_loudness_lufs=target_lufs,
        remove_silence_recommended=bool(remove_silence_requested and total_sil > 0),
        silence_intervals_flagged=total_sil,
        clipping_warning=clipping,
        music_bpm_target=bpm_target,
        notes=notes,
    )

