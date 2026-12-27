"""Lightweight cached waveform peak generator using FFmpeg mono 4kHz PCM stdout."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np

from app import config
from app.engines.audio.models import WaveformResponse
from app.utils.files import ensure_within

_DEFAULT_BINS = 120
_SAMPLE_RATE = 4000


def _cache_file(asset_id: str, file_size: int, mtime_ns: int, bins: int) -> Path:
    cache_dir = config.DATA_ROOT / "waveform_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(f"{asset_id}:{file_size}:{mtime_ns}:{bins}".encode("utf-8")).hexdigest()
    return ensure_within(cache_dir, cache_dir / f"{key}.json")


def generate_waveform(
    asset_id: str,
    audio_path: Path,
    duration_sec: float | None,
    bins: int = _DEFAULT_BINS,
    timeout_sec: int = 45,
) -> WaveformResponse:
    """Compute normalized [0..1] peak bins without loading full uncompressed audio into browser."""
    if not audio_path.is_file():
        raise FileNotFoundError(f"Audio file not found for asset '{asset_id}'.")

    safe_bins = max(16, min(512, int(bins)))
    st = audio_path.stat()
    cfile = _cache_file(asset_id, int(st.st_size), int(st.st_mtime_ns), safe_bins)
    if cfile.is_file():
        data = json.loads(cfile.read_text(encoding="utf-8"))
        return WaveformResponse(**data, cached=True)

    ffmpeg = os.environ.get("FRAMELAB_FFMPEG_PATH") or shutil.which("ffmpeg") or "ffmpeg"
    # Cap decoding at 10 minutes to guard low-RAM machines
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-loglevel", "error",
        "-t", "600",
        "-i", str(audio_path),
        "-vn",
        "-ac", "1",
        "-ar", str(_SAMPLE_RATE),
        "-f", "s16le",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=timeout_sec)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg waveform extraction failed: {proc.stderr.decode('utf-8', 'ignore')[-300:]}")

    samples = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    if samples.size == 0:
        peaks = [0.0] * safe_bins
    else:
        chunks = np.array_split(np.abs(samples), safe_bins)
        raw_peaks = [float(np.max(ch)) if ch.size > 0 else 0.0 for ch in chunks]
        max_p = max(raw_peaks) if raw_peaks else 0.0
        peaks = [round(p / max_p, 4) if max_p > 1e-5 else 0.0 for p in raw_peaks]

    dur_ms = int(round((duration_sec or (samples.size / _SAMPLE_RATE)) * 1000))
    payload = {"asset_id": asset_id, "bins": safe_bins, "duration_ms": max(0, dur_ms), "peaks": peaks}
    cfile.write_text(json.dumps(payload), encoding="utf-8")
    return WaveformResponse(**payload, cached=False)

