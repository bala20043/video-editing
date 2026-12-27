"""Strict post-render export validator using FFprobe + FFmpeg full decode check."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from app.engines.rendering.models import RenderProfile, ValidationReport


def _parse_fps(raw: str | None) -> float | None:
    if not raw:
        return None
    if "/" in raw:
        num, _, den = raw.partition("/")
        try:
            d = float(den)
            return round(float(num) / d, 3) if d > 0 else None
        except ValueError:
            return None
    try:
        return round(float(raw), 3)
    except ValueError:
        return None


def validate_rendered_output(
    output_path: Path,
    profile: RenderProfile,
    expected_duration_ms: int,
    expected_audio: bool,
    duration_tolerance_ms: int = 350,
) -> ValidationReport:
    """Verify existence, size, streams, duration, resolution, fps, codecs & decode integrity."""
    errors: list[str] = []
    if not output_path.is_file():
        return ValidationReport(
            valid=False,
            file_exists=False,
            expected_audio=expected_audio,
            expected_duration_ms=expected_duration_ms,
            errors=["Output MP4 file does not exist."],
        )

    size = int(output_path.stat().st_size)
    if size <= 0:
        return ValidationReport(
            valid=False,
            file_exists=True,
            file_size_bytes=0,
            expected_audio=expected_audio,
            expected_duration_ms=expected_duration_ms,
            errors=["Output MP4 file is empty (0 bytes)."],
        )

    ffprobe = os.environ.get("FRAMELAB_FFPROBE_PATH") or shutil.which("ffprobe") or "ffprobe"
    proc = subprocess.run(
        [
            ffprobe, "-v", "error",
            "-show_entries", "format=duration,format_name,size",
            "-show_entries", "stream=codec_type,codec_name,width,height,r_frame_rate",
            "-of", "json",
            str(output_path),
        ],
        capture_output=True, text=True, timeout=20,
    )
    if proc.returncode != 0:
        return ValidationReport(
            valid=False,
            file_exists=True,
            file_size_bytes=size,
            expected_audio=expected_audio,
            expected_duration_ms=expected_duration_ms,
            errors=[f"FFprobe failed to read output: {proc.stderr[-300:]}"],
        )

    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    has_v = v_stream is not None
    has_a = a_stream is not None
    if not has_v:
        errors.append("Missing video stream in rendered output.")
    if expected_audio and not has_a:
        errors.append("Expected audio stream is missing in rendered output.")

    dur_ms = int(round(float(fmt.get("duration") or 0.0) * 1000))
    diff_ms = abs(dur_ms - expected_duration_ms)
    if expected_duration_ms > 0 and diff_ms > duration_tolerance_ms:
        errors.append(
            f"Rendered duration ({dur_ms} ms) differs from expected ({expected_duration_ms} ms) by {diff_ms} ms."
        )

    width = v_stream.get("width") if v_stream else None
    height = v_stream.get("height") if v_stream else None
    if width != profile.width or height != profile.height:
        errors.append(
            f"Rendered resolution ({width}x{height}) does not match profile ({profile.width}x{profile.height})."
        )

    fps = _parse_fps(v_stream.get("r_frame_rate")) if v_stream else None
    if not fps or fps <= 0:
        errors.append("Rendered video frame rate is invalid.")

    # Full decode integrity check (null muxer, zero output disk usage)
    ffmpeg = os.environ.get("FRAMELAB_FFMPEG_PATH") or shutil.which("ffmpeg") or "ffmpeg"
    dec = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(output_path), "-f", "null", "-"],
        capture_output=True, text=True, timeout=120,
    )
    decode_ok = dec.returncode == 0
    if not decode_ok:
        errors.append(f"FFmpeg decode verification failed: {dec.stderr[-300:]}")

    return ValidationReport(
        valid=(len(errors) == 0),
        file_exists=True,
        file_size_bytes=size,
        has_video_stream=has_v,
        has_audio_stream=has_a,
        expected_audio=expected_audio,
        duration_ms=dur_ms,
        expected_duration_ms=expected_duration_ms,
        duration_diff_ms=diff_ms,
        width=width,
        height=height,
        fps=fps,
        video_codec=v_stream.get("codec_name") if v_stream else None,
        audio_codec=a_stream.get("codec_name") if a_stream else None,
        decode_ok=decode_ok,
        errors=errors,
    )

