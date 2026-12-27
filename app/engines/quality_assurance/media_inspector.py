"""FFprobe metadata inspector for rendered exports (never modifies files)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any


def parse_fps(raw: str | None) -> float | None:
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


def get_tool_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    for name in ("ffmpeg", "ffprobe"):
        exe = os.environ.get(f"FRAMELAB_{name.upper()}_PATH") or shutil.which(name) or name
        try:
            p = subprocess.run([exe, "-version"], capture_output=True, text=True, timeout=10)
            if p.returncode == 0 and p.stdout:
                versions[name] = p.stdout.splitlines()[0].strip()
        except Exception:
            versions[name] = "unavailable"
    return versions


def inspect_export(file_path: Path, timeout_sec: int = 25) -> dict[str, Any]:
    if not file_path.is_file():
        return {"exists": False, "size_bytes": 0, "error": "Export file does not exist."}
    size = int(file_path.stat().st_size)
    if size == 0:
        return {"exists": True, "size_bytes": 0, "error": "Export file is empty (0 bytes)."}

    ffprobe = os.environ.get("FRAMELAB_FFPROBE_PATH") or shutil.which("ffprobe") or "ffprobe"
    proc = subprocess.run(
        [
            ffprobe, "-v", "error",
            "-show_entries", "format=format_name,duration,size,bit_rate",
            "-show_entries", "stream=index,codec_type,codec_name,width,height,r_frame_rate,avg_frame_rate,start_time,duration,nb_frames,sample_rate,channels,pix_fmt",
            "-of", "json",
            str(file_path),
        ],
        capture_output=True, text=True, timeout=timeout_sec,
    )
    if proc.returncode != 0:
        return {"exists": True, "size_bytes": size, "error": f"FFprobe failed: {proc.stderr[-300:]}"}

    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    return {
        "exists": True,
        "size_bytes": size,
        "format": fmt,
        "video_stream": v_stream,
        "audio_stream": a_stream,
        "error": None,
    }

