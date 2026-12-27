"""Filesystem safety helpers, UUID validation, and FFprobe media inspection."""

from __future__ import annotations

import json
import mimetypes
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def validate_uuid(value: str, field_name: str = "id") -> str:
    try:
        return str(uuid.UUID(str(value).strip()))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError(f"Invalid UUID for {field_name}.") from exc


def sanitize_original_filename(filename: str) -> str:
    base = os.path.basename((filename or "").replace("\\", "/")).strip()
    if not base or base in {".", ".."}:
        raise ValueError("Invalid filename.")
    cleaned = _SAFE_NAME_RE.sub("_", base).strip("._")
    if not cleaned:
        raise ValueError("Filename contains no safe characters.")
    if len(cleaned) > 180:
        stem, dot, ext = cleaned.rpartition(".")
        cleaned = f"{stem[:160]}{dot}{ext[:18]}" if dot else cleaned[:180]
    return cleaned


def ensure_within(root: Path, target: Path) -> Path:
    r = root.resolve()
    t = target.resolve()
    if t != r and r not in t.parents:
        raise ValueError("Path escapes allowed storage root.")
    return t


def guess_mime(filename: str, fallback: str = "application/octet-stream") -> str:
    mt, _ = mimetypes.guess_type(filename)
    return mt or fallback


def probe_media(path: Path, role: str) -> dict[str, Any]:
    """Inspect uploaded media with ffprobe and reject unreadable/corrupt video or audio."""
    if role == "image":
        # Lightweight header verification using Pillow
        from PIL import Image

        with Image.open(path) as img:
            img.verify()
        with Image.open(path) as img:
            return {"width": img.width, "height": img.height, "format": img.format, "duration": None}

    ffprobe = os.environ.get("FRAMELAB_FFPROBE_PATH") or shutil.which("ffprobe") or "ffprobe"
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v", "error",
                "-show_entries", "format=format_name,duration,size",
                "-show_entries", "stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels",
                "-of", "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("ffprobe executable not found in PATH.") from exc
    if proc.returncode != 0:
        raise ValueError("Uploaded file is not a valid readable media container.")

    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    video_s = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_s = next((s for s in streams if s.get("codec_type") == "audio"), None)

    if role in {"raw", "reference"} and video_s is None:
        raise ValueError("Uploaded video contains no valid video stream.")
    if role == "audio" and audio_s is None:
        raise ValueError("Uploaded audio contains no valid audio stream.")

    duration = None
    try:
        if fmt.get("duration") is not None:
            duration = round(float(fmt["duration"]), 3)
    except (TypeError, ValueError):
        duration = None

    return {
        "format_name": fmt.get("format_name"),
        "duration": duration,
        "video_codec": video_s.get("codec_name") if video_s else None,
        "width": video_s.get("width") if video_s else None,
        "height": video_s.get("height") if video_s else None,
        "fps": video_s.get("r_frame_rate") if video_s else None,
        "audio_codec": audio_s.get("codec_name") if audio_s else None,
        "sample_rate": int(audio_s["sample_rate"]) if audio_s and audio_s.get("sample_rate") else None,
        "channels": audio_s.get("channels") if audio_s else None,
    }

