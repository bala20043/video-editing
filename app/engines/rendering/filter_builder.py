"""Composable FFmpeg video & speed filter helpers (integer ms -> exact seconds strings)."""

from __future__ import annotations

from app.engines.rendering.models import RenderProfile
from app.engines.timeline.models import TimelineClip


def ms_to_sec_str(ms: int) -> str:
    return f"{max(0, int(ms)) / 1000.0:.3f}"


def build_atempo_chain(speed: float) -> list[str]:
    """Build chained FFmpeg `atempo` filters supporting 0.25x..4.0x safely."""
    rem = float(speed)
    filters: list[str] = []
    while rem > 2.0:
        filters.append("atempo=2.0")
        rem /= 2.0
    while rem < 0.5:
        filters.append("atempo=0.5")
        rem /= 0.5
    if abs(rem - 1.0) > 1e-3:
        filters.append(f"atempo={rem:.4f}")
    return filters


def build_video_clip_filter(
    input_idx: int,
    out_label: str,
    clip: TimelineClip,
    profile: RenderProfile,
    is_image: bool = False,
) -> str:
    """Build FFmpeg filter chain for one trimmed/scaled/positioned video or image clip."""
    chain: list[str] = []
    in_s = ms_to_sec_str(clip.source_in_ms)
    out_s = ms_to_sec_str(clip.source_out_ms)
    dur_s = ms_to_sec_str(clip.duration_ms)
    start_s = ms_to_sec_str(clip.timeline_start_ms)

    if is_image:
        chain.append(f"trim=duration={dur_s},setpts=PTS-STARTPTS")
    else:
        chain.append(f"trim=start={in_s}:end={out_s},setpts=PTS-STARTPTS")
        if abs(clip.playback_speed - 1.0) > 1e-3:
            chain.append(f"setpts=PTS/{clip.playback_speed:.4f}")

    # Scale to fit target canvas, pad with black for aspect-ratio mismatch
    w, h = profile.width, profile.height
    chain.append(
        f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps={profile.fps}"
    )

    # Optional fade-in / fade-out specified in clip.effects
    fade_in_ms = int(clip.effects.get("fade_in_ms") or 0)
    fade_out_ms = int(clip.effects.get("fade_out_ms") or 0)
    if fade_in_ms > 0:
        fi = ms_to_sec_str(min(fade_in_ms, clip.duration_ms))
        chain.append(f"fade=t=in:st=0:d={fi}")
    if fade_out_ms > 0:
        fo_dur = min(fade_out_ms, clip.duration_ms)
        fo_start = max(0, clip.duration_ms - fo_dur)
        chain.append(f"fade=t=out:st={ms_to_sec_str(fo_start)}:d={ms_to_sec_str(fo_dur)}")

    # Position clip on master timeline axis
    chain.append(f"setpts=PTS+{start_s}/TB")
    return f"[{input_idx}:v]" + ",".join(chain) + f"[{out_label}]"

