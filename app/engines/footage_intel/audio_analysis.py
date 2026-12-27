"""Footage audio analysis reusing Phase 3 FFmpeg ebur128/silencedetect."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from app.engines.footage_intel.models import FootageAudioAnalysis, TimeInterval
from app.engines.reference_intel.audio_analysis import analyze_audio as _ref_analyze_audio


def analyze_footage_audio(
    asset_id: str,
    video_path: Path,
    has_audio: bool,
    duration_sec: float | None,
    tmp_dir: Path,
    cancel_check: Callable[[], bool] | None = None,
) -> FootageAudioAnalysis:
    """Reuse Phase 3 audio metrics and derive clipping, noise indicator & non-Whisper speech activity."""
    ref = _ref_analyze_audio(
        media_path=video_path,
        has_audio=has_audio,
        audio_duration_sec=duration_sec,
        tmp_dir=tmp_dir,
        cancel_check=cancel_check,
    )
    if not ref.has_audio:
        return FootageAudioAnalysis(
            asset_id=asset_id,
            has_audio=False,
            warnings=ref.warnings,
            speech_note="Video contains no audio stream.",
        )

    clipping = bool(ref.true_peak_dbfs is not None and ref.true_peak_dbfs >= -0.3)

    # Lightweight noise indicator based on silence ratio vs RMS energy
    noise_indicator = "unknown"
    if ref.rms_energy_mean is not None:
        if ref.silence_ratio is not None and ref.silence_ratio >= 0.45 and ref.rms_energy_mean < 0.05:
            noise_indicator = "low"
        elif ref.rms_energy_mean > 0.25:
            noise_indicator = "high"
        else:
            noise_indicator = "moderate"

    # Approximate non-silent activity ratio (does NOT run Whisper)
    speech_activity = None
    if ref.silence_ratio is not None:
        speech_activity = round(max(0.0, min(1.0, 1.0 - ref.silence_ratio)), 4)

    intervals = [
        TimeInterval(start_sec=s.start_sec, end_sec=s.end_sec, duration_sec=s.duration_sec)
        for s in ref.silence_intervals
    ]

    return FootageAudioAnalysis(
        asset_id=asset_id,
        has_audio=True,
        audio_duration_sec=ref.audio_duration_sec,
        integrated_loudness_lufs=ref.integrated_loudness_lufs,
        true_peak_dbfs=ref.true_peak_dbfs,
        clipping_detected=clipping,
        rms_energy_mean=ref.rms_energy_mean,
        rms_energy_peak=ref.rms_energy_peak,
        noise_floor_indicator=noise_indicator,  # type: ignore[arg-type]
        silence_intervals=intervals,
        silence_ratio=ref.silence_ratio,
        speech_activity_ratio=speech_activity,
        speech_transcription_enabled=False,
        speech_note="Estimated via silence ratio only; Whisper transcription is disabled by default to preserve RAM.",
        warnings=ref.warnings,
    )

