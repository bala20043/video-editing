"""FFmpeg overlay composition helper placing transparent WebM overlays over rendered MP4."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from app.engines.overlays.models import OverlaySpec
from app.engines.rendering.filter_builder import ms_to_sec_str


def compose_overlays_onto_video(
    base_video: Path,
    overlay_items: list[tuple[OverlaySpec, Path]],
    output_path: Path,
    timeout_sec: int = 300,
) -> Path:
    """Composite one or more alpha-channel overlay videos over base_video, copying audio."""
    if not overlay_items:
        return base_video

    ffmpeg = os.environ.get("FRAMELAB_FFMPEG_PATH") or shutil.which("ffmpeg") or "ffmpeg"
    cmd: list[str] = [ffmpeg, "-y", "-hide_banner", "-nostats", "-i", str(base_video)]
    for _spec, asset_path in overlay_items:
        cmd.extend(["-c:v", "libvpx", "-i", str(asset_path)])

    filters: list[str] = []
    cur = "0:v"
    for idx, (spec, _asset_path) in enumerate(
        sorted(overlay_items, key=lambda x: (x[0].layer_index, x[0].start_ms)),
        start=1,
    ):
        st_s = ms_to_sec_str(spec.start_ms)
        en_s = ms_to_sec_str(spec.start_ms + spec.duration_ms)
        lbl_ov = f"ol{idx}"
        lbl_out = f"comp{idx}"
        filters.append(f"[{idx}:v]setpts=PTS+{st_s}/TB[{lbl_ov}]")
        filters.append(
            f"[{cur}][{lbl_ov}]overlay=0:0:enable='between(t,{st_s},{en_s})':eof_action=pass:format=auto[{lbl_out}]"
        )
        cur = lbl_out

    cmd.extend([
        "-filter_complex", ";".join(filters),
        "-map", f"[{cur}]",
        "-map", "0:a?",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-threads", "2",
        "-pix_fmt", "yuv420p",
        "-c:a", "copy",
        "-movflags", "+faststart",
        str(output_path),
    ])
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
    if proc.returncode != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
        raise RuntimeError(f"FFmpeg overlay composition failed: {proc.stderr[-500:]}")
    return output_path

