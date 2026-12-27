"""Bounded, low-RAM audio loudness (ebur128), silence detection, energy & optional BPM analysis."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable

import numpy as np

from app.engines.reference_intel.models import AudioProfile, SilenceInterval

_LUFS_RE = re.compile(r"I:\s*(-?[0-9]+(?:\.[0-9]+)?)\s*LUFS")
_LRA_RE = re.compile(r"LRA:\s*([0-9]+(?:\.[0-9]+)?)\s*LU")
_PEAK_RE = re.compile(r"Peak:\s*(-?[0-9]+(?:\.[0-9]+)?)\s*dBFS")
_SILENCE_START_RE = re.compile(r"silence_start:\s*([0-9]+(?:\.[0-9]+)?)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*([0-9]+(?:\.[0-9]+)?)\s*\|\s*silence_duration:\s*([0-9]+(?:\.[0-9]+)?)")

_MAX_BPM_SEGMENT_SEC = 60.0
_BPM_SAMPLE_RATE = 11025


def _parse_ebur128(stderr: str) -> tuple[float | None, float | None, float | None]:
    # Take the final summary block values
    lufs_matches = _LUFS_RE.findall(stderr)
    lra_matches = _LRA_RE.findall(stderr)
    peak_matches = _PEAK_RE.findall(stderr)
    lufs = float(lufs_matches[-1]) if lufs_matches else None
    lra = float(lra_matches[-1]) if lra_matches else None
    peak = float(peak_matches[-1]) if peak_matches else None
    # Filter -inf sentinel emitted on pure silence
    if lufs is not None and lufs <= -70.0:
        lufs = None
    if peak is not None and peak <= -99.0:
        peak = None
    return lufs, lra, peak


def _parse_silences(stderr: str, duration_sec: float | None) -> list[SilenceInterval]:
    intervals: list[SilenceInterval] = []
    current_start: float | None = None
    for line in stderr.splitlines():
        ms = _SILENCE_START_RE.search(line)
        if ms:
            current_start = float(ms.group(1))
            continue
        me = _SILENCE_END_RE.search(line)
        if me:
            end_t = float(me.group(1))
            dur = float(me.group(2))
            start_t = current_start if current_start is not None else max(0.0, end_t - dur)
            intervals.append(
                SilenceInterval(
                    start_sec=round(start_t, 3),
                    end_sec=round(end_t, 3),
                    duration_sec=round(dur, 3),
                )
            )
            current_start = None
    # Close trailing silence that reached EOF
    if current_start is not None and duration_sec is not None and duration_sec > current_start:
        dur = duration_sec - current_start
        if dur >= 0.05:
            intervals.append(
                SilenceInterval(
                    start_sec=round(current_start, 3),
                    end_sec=round(duration_sec, 3),
                    duration_sec=round(dur, 3),
                )
            )
    return intervals


def _estimate_energy_and_bpm(
    media_path: Path,
    ffmpeg: str,
    tmp_dir: Path,
    duration_sec: float | None,
    timeout_sec: int = 45,
) -> tuple[float | None, float | None, float | None, float | None, str]:
    """Extract at most 60s of mono 11025 Hz WAV to compute RMS energy & librosa BPM safely."""
    seg_dur = min(_MAX_BPM_SEGMENT_SEC, duration_sec) if duration_sec else _MAX_BPM_SEGMENT_SEC
    wav_path = tmp_dir / "audio_sample_11k.wav"
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel", "error",
        "-t", f"{seg_dur:.2f}",
        "-i", str(media_path),
        "-vn",
        "-ac", "1",
        "-ar", str(_BPM_SAMPLE_RATE),
        "-c:a", "pcm_s16le",
        str(wav_path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
    except subprocess.TimeoutExpired:
        return None, None, None, None, "Audio downsampling timed out; BPM could not be estimated."
    if proc.returncode != 0 or not wav_path.is_file() or wav_path.stat().st_size == 0:
        return None, None, None, None, "Unable to decode audio sample for BPM estimation."

    try:
        import soundfile as sf

        y, sr = sf.read(str(wav_path), dtype="float32")
    except Exception as exc:
        return None, None, None, None, f"Failed to read sampled audio ({exc})."

    if y.size == 0:
        return None, None, None, None, "Decoded audio sample is empty."

    rms_peak = float(np.sqrt(np.mean(np.square(y[: min(len(y), sr)])))) if len(y) > 0 else 0.0
    frame_len = max(1, sr // 4)  # 250ms energy windows
    trimmed = y[: (len(y) // frame_len) * frame_len]
    if trimmed.size > 0:
        win_rms = np.sqrt(np.mean(np.square(trimmed.reshape(-1, frame_len)), axis=1))
        rms_mean = round(float(np.mean(win_rms)), 5)
        rms_peak = round(float(np.max(win_rms)), 5)
    else:
        rms_mean = round(float(np.sqrt(np.mean(np.square(y)))), 5)
        rms_peak = round(rms_mean, 5)

    # Check if audio is effectively silent before invoking beat tracker
    if rms_peak < 0.005:
        return rms_mean, rms_peak, None, None, "Audio is silent or near-silent; BPM cannot be estimated."

    if len(y) < sr * 3:
        return rms_mean, rms_peak, None, None, "Audio segment shorter than 3s; BPM cannot be estimated reliably."

    try:
        import librosa

        onset_env = librosa.onset.onset_strength(y=y, sr=sr)
        if float(np.std(onset_env)) < 0.05:
            return rms_mean, rms_peak, None, None, "Insufficient rhythmic onset variation; BPM is inconclusive."
        tempo, beats = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr)
        bpm_val = float(np.atleast_1d(tempo)[0])
        if not np.isfinite(bpm_val) or bpm_val < 30.0 or bpm_val > 240.0 or len(beats) < 3:
            return rms_mean, rms_peak, None, None, "Detected tempo fell outside reliable rhythmic bounds."
        conf = round(min(0.9, 0.35 + (len(beats) / 60.0)), 3)
        return (
            rms_mean,
            rms_peak,
            round(bpm_val, 1),
            conf,
            f"Estimated from first {seg_dur:.1f}s mono 11kHz segment using librosa beat_track ({len(beats)} beats).",
        )
    except Exception as exc:
        return rms_mean, rms_peak, None, None, f"BPM estimation unavailable ({exc})."


def analyze_audio(
    media_path: Path,
    has_audio: bool,
    audio_duration_sec: float | None,
    tmp_dir: Path,
    silence_threshold_db: float = -35.0,
    silence_min_duration_sec: float = 0.4,
    timeout_sec: int = 90,
    cancel_check: Callable[[], bool] | None = None,
) -> AudioProfile:
    """Analyze audio loudness (ebur128), silence intervals, energy, and bounded BPM."""
    if not has_audio:
        return AudioProfile(
            has_audio=False,
            audio_duration_sec=None,
            bpm_note="Video contains no audio stream.",
            warnings=["No audio stream detected; audio metrics skipped."],
        )

    if cancel_check and cancel_check():
        raise InterruptedError("Cancelled during audio analysis.")

    ffmpeg = os.environ.get("FRAMELAB_FFMPEG_PATH") or shutil.which("ffmpeg") or "ffmpeg"
    warnings: list[str] = []

    # Integrated loudness + peak via ebur128
    cmd_lufs = [
        ffmpeg,
        "-hide_banner",
        "-nostats",
        "-i", str(media_path),
        "-vn",
        "-af", "ebur128=peak=true",
        "-f", "null",
        "-",
    ]
    lufs = lra = peak = None
    try:
        proc_l = subprocess.run(cmd_lufs, capture_output=True, text=True, timeout=timeout_sec)
        if proc_l.returncode == 0:
            lufs, lra, peak = _parse_ebur128(proc_l.stderr or "")
            if lufs is None:
                warnings.append("Integrated loudness could not be measured (signal may be silent).")
        else:
            warnings.append("FFmpeg ebur128 returned a non-zero exit status.")
    except subprocess.TimeoutExpired:
        warnings.append(f"Audio loudness analysis timed out after {timeout_sec}s.")

    if cancel_check and cancel_check():
        raise InterruptedError("Cancelled during silence detection.")

    # Silence detection
    cmd_sil = [
        ffmpeg,
        "-hide_banner",
        "-nostats",
        "-i", str(media_path),
        "-vn",
        "-af", f"silencedetect=noise={silence_threshold_db}dB:d={silence_min_duration_sec}",
        "-f", "null",
        "-",
    ]
    silences: list[SilenceInterval] = []
    try:
        proc_s = subprocess.run(cmd_sil, capture_output=True, text=True, timeout=timeout_sec)
        if proc_s.returncode == 0:
            silences = _parse_silences(proc_s.stderr or "", audio_duration_sec)
        else:
            warnings.append("FFmpeg silencedetect returned a non-zero exit status.")
    except subprocess.TimeoutExpired:
        warnings.append(f"Silence detection timed out after {timeout_sec}s.")

    total_sil = sum(s.duration_sec for s in silences)
    sil_ratio = round(min(1.0, total_sil / audio_duration_sec), 4) if audio_duration_sec and audio_duration_sec > 0 else None

    if cancel_check and cancel_check():
        raise InterruptedError("Cancelled during BPM estimation.")

    rms_mean, rms_peak, bpm, bpm_conf, bpm_note = _estimate_energy_and_bpm(
        media_path, ffmpeg, tmp_dir, audio_duration_sec, timeout_sec=min(60, timeout_sec)
    )

    return AudioProfile(
        has_audio=True,
        audio_duration_sec=round(audio_duration_sec, 3) if audio_duration_sec is not None else None,
        integrated_loudness_lufs=round(lufs, 2) if lufs is not None else None,
        loudness_range_lu=round(lra, 2) if lra is not None else None,
        true_peak_dbfs=round(peak, 2) if peak is not None else None,
        rms_energy_mean=rms_mean,
        rms_energy_peak=rms_peak,
        silence_threshold_db=silence_threshold_db,
        silence_intervals=silences[:50],
        silence_ratio=sil_ratio,
        estimated_bpm=bpm,
        bpm_confidence=bpm_conf,
        bpm_note=bpm_note,
        warnings=warnings,
    )

