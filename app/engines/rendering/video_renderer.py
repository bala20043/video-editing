"""Build FFmpeg video composition graph across multiple tracks respecting visibility & order."""

from __future__ import annotations

from app.engines.rendering.filter_builder import build_video_clip_filter, ms_to_sec_str
from app.engines.rendering.models import RenderProfile, ResolvedClipMedia
from app.engines.timeline.models import TimelineClip, Track


def build_video_composition_graph(
    tracks: list[Track],
    clips: list[TimelineClip],
    clip_input_map: dict[str, int],
    resolved: dict[str, ResolvedClipMedia],
    profile: RenderProfile,
    total_duration_ms: int,
) -> tuple[list[str], str]:
    """Compose visible video/image clips onto a black canvas in track order."""
    dur_s = ms_to_sec_str(total_duration_ms)
    filters: list[str] = [
        f"color=c=black:s={profile.width}x{profile.height}:r={profile.fps}:d={dur_s}[base]"
    ]

    # Higher order_index overlays on top of lower order_index (V1 underneath V2)
    track_map = {t.id: t for t in tracks}
    video_clips = []
    for c in clips:
        t = track_map.get(c.track_id)
        if not t or t.track_type != "video" or not t.visible:
            continue
        info = resolved.get(c.id)
        if not info or not info.has_video:
            continue
        video_clips.append((t.order_index, c.timeline_start_ms, c, info))

    video_clips.sort(key=lambda item: (item[0], item[1]))
    current = "base"

    for idx, (_ord, _start, clip, info) in enumerate(video_clips):
        lbl = f"vc{idx}"
        is_img = info.role == "image" or clip.clip_type == "image"
        filters.append(build_video_clip_filter(clip_input_map[clip.id], lbl, clip, profile, is_image=is_img))

        next_lbl = f"ov{idx}"
        st_s = ms_to_sec_str(clip.timeline_start_ms)
        en_s = ms_to_sec_str(clip.timeline_end_ms)
        filters.append(
            f"[{current}][{lbl}]overlay=enable='between(t,{st_s},{en_s})':eof_action=pass:shortest=0[{next_lbl}]"
        )
        current = next_lbl

    # Normalize final pixel format & exact output duration
    filters.append(f"[{current}]format=yuv420p,trim=duration={dur_s},setpts=PTS-STARTPTS[vout]")
    return filters, "[vout]"

