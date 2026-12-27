"""FFprobe metadata extraction (including rotation, aspect ratio & streaming SHA-256)."""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import subprocess
from pathlib import Path

from app.engines.footage_intel.models import RawVideoMetadata


def compute_sha256(path: Path, chunk_bytes: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            buf = fh.read(chunk_bytes)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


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


def _aspect_ratio_label(width: int | None, height: int | None) -> str | None:
    if not width or not height or width <= 0 or height <= 0:
        return None
    g = math.gcd(width, height)
    rw, rh = width // g, height // g
    if rw > 40 or rh > 40:
        ratio = width / height
        if abs(ratio - 16 / 9) < 0.08:
            return "16:9"
        if abs(ratio - 9 / 16) < 0.08:
            return "9:16"
        if abs(ratio - 1.0) < 0.05:
            return "1:1"
        if abs(ratio - 4 / 3) < 0.08:
            return "4:3"
        return f"{ratio:.2f}:1"
    return f"{rw}:{rh}"


def probe_raw_video(
    asset_id: str,
    filename: str,
    video_path: Path,
    file_size: int | None = None,
    compute_hash: bool = True,
    timeout_sec: int = 20,
) -> RawVideoMetadata:
    """Inspect raw video container & streams with FFprobe."""
    if not video_path.is_file():
        raise FileNotFoundError(f"Raw video file not found: {filename}")

    ffprobe = os.environ.get("FRAMELAB_FFPROBE_PATH") or shutil.which("ffprobe") or "ffprobe"
    cmd = [
        ffprobe,
        "-v", "error",
        "-show_entries", "format=format_name,duration,size",
        "-show_entries", "stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels:stream_tags=rotate:stream_side_data=rotation",
        "-of", "json",
        str(video_path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
    except FileNotFoundError as exc:
        raise RuntimeError("ffprobe executable not found in PATH.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"ffprobe timed out after {timeout_sec}s for '{filename}'.") from exc

    if proc.returncode != 0:
        raise ValueError(f"Uploaded video '{filename}' is not a readable media container.")

    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    video_s = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_s = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video_s is None:
        raise ValueError(f"Uploaded video '{filename}' contains no valid video stream.")

    rotation = 0
    tags = video_s.get("tags") or {}
    if "rotate" in tags:
        try:
            rotation = int(float(tags["rotate"])) % 360
        except (TypeError, ValueError):
            rotation = 0
    else:
        for sd in video_s.get("side_data_list") or []:
            if "rotation" in sd:
                try:
                    rotation = int(float(sd["rotation"])) % 360
                    break
                except (TypeError, ValueError):
                    pass

    duration = 0.0
    try:
        if fmt.get("duration") is not None:
            duration = round(float(fmt["duration"]), 3)
    except (TypeError, ValueError):
        duration = 0.0

    width = video_s.get("width")
    height = video_s.get("height")
    actual_size = file_size if file_size is not None else video_path.stat().st_size

    return RawVideoMetadata(
        asset_id=asset_id,
        filename=filename,
        duration_sec=duration,
        width=width,
        height=height,
        aspect_ratio=_aspect_ratio_label(width, height),
        rotation=rotation,
        fps=_parse_fps(video_s.get("r_frame_rate")),
        video_codec=video_s.get("codec_name"),
        audio_codec=audio_s.get("codec_name") if audio_s else None,
        has_audio=audio_s is not None,
        sample_rate=int(audio_s["sample_rate"]) if audio_s and audio_s.get("sample_rate") else None,
        channels=audio_s.get("channels") if audio_s else None,
        file_size=int(actual_size),
        sha256=compute_sha256(video_path) if compute_hash else None,
    )

