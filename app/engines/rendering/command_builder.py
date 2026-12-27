"""Construct safe, low-RAM CPU FFmpeg command lists from a real Phase 5 timeline."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from app.engines.rendering.audio_mixer import build_audio_mix_graph
from app.engines.rendering.models import RenderProfile, ResolvedClipMedia
from app.engines.rendering.video_renderer import build_video_composition_graph
from app.engines.timeline.models import Timeline


def compute_timeline_duration_ms(timeline: Timeline) -> int:
    if not timeline.clips:
        raise ValueError("Timeline contains no clips to render.")
    return max(c.timeline_end_ms for c in timeline.clips)


def build_ffmpeg_command(
    timeline: Timeline,
    resolved: dict[str, ResolvedClipMedia],
    profile: RenderProfile,
    output_path: Path,
    filter_script_path: Path | None = None,
) -> tuple[list[str], dict[str, Any]]:
    """Build FFmpeg CLI args and metadata summary (no shell=True, safe list args)."""
    ffmpeg = os.environ.get("FRAMELAB_FFMPEG_PATH") or shutil.which("ffmpeg") or "ffmpeg"
    total_ms = compute_timeline_duration_ms(timeline)

    cmd: list[str] = [ffmpeg, "-y", "-hide_banner", "-nostats", "-progress", "pipe:1"]

    # Map each clip to its own input stream index so duplicate asset usage with different trims works cleanly
    clip_input_map: dict[str, int] = {}
    for idx, clip in enumerate(timeline.clips):
        info = resolved[clip.id]
        if info.role == "image" or clip.clip_type == "image":
            dur_s = f"{max(0.1, clip.duration_ms / 1000.0):.3f}"
            cmd.extend(["-loop", "1", "-t", dur_s, "-i", info.file_path])
        else:
            cmd.extend(["-i", info.file_path])
        clip_input_map[clip.id] = idx

    v_filters, v_out = build_video_composition_graph(
        timeline.tracks, timeline.clips, clip_input_map, resolved, profile, total_ms
    )
    a_filters, a_out = build_audio_mix_graph(
        timeline.tracks, timeline.clips, clip_input_map, resolved, profile, total_ms, project_id=timeline.project_id
    )
    full_graph = ";".join([*v_filters, *a_filters])

    if filter_script_path is not None:
        filter_script_path.parent.mkdir(parents=True, exist_ok=True)
        filter_script_path.write_text(full_graph, encoding="utf-8")
    # Pass filter_complex directly for compatibility with FFmpeg 9.x (which removed -filter_complex_script)
    cmd.extend(["-filter_complex", full_graph])

    cmd.extend(["-map", v_out])
    has_expected_audio = a_out is not None
    if a_out is not None:
        cmd.extend(["-map", a_out, "-c:a", profile.audio_codec, "-b:a", profile.audio_bitrate])
    else:
        cmd.append("-an")

    cmd.extend([
        "-c:v", profile.video_codec,
        "-preset", profile.encoder_preset,
        "-crf", str(profile.crf),
        "-threads", str(profile.threads),
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        "-r", str(profile.fps),
        "-t", f"{total_ms / 1000.0:.3f}",
        str(output_path),
    ])

    plan_meta = {
        "total_duration_ms": total_ms,
        "expected_audio": has_expected_audio,
        "input_count": len(timeline.clips),
        "filter_graph": full_graph,
    }
    return cmd, plan_meta

