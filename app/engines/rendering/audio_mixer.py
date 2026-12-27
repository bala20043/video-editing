"""Multitrack FFmpeg audio mixer respecting mute/solo, volume, speed, fades & loudness."""

from __future__ import annotations

from app.engines.audio.automation import build_volume_expression
from app.engines.audio.ducking import build_ducking_gain_expr, get_ducking_settings
from app.engines.rendering.filter_builder import build_atempo_chain, ms_to_sec_str
from app.engines.rendering.models import RenderProfile, ResolvedClipMedia
from app.engines.timeline.models import TimelineClip, Track


def _is_music_track(track: Track) -> bool:
    if track.category == "music":
        return True
    return "music" in track.name.lower()


def compute_active_audio_tracks(tracks: list[Track]) -> set[str]:
    """Apply standard NLE mute/solo logic to audio & video tracks."""
    any_audio_solo = any(t.solo for t in tracks if t.track_type == "audio")
    active: set[str] = set()
    for t in tracks:
        if t.muted:
            continue
        if t.track_type == "audio":
            if any_audio_solo and not t.solo:
                continue
            active.add(t.id)
        elif t.track_type == "video" and t.visible and not any_audio_solo:
            active.add(t.id)
    return active


def build_audio_mix_graph(
    tracks: list[Track],
    clips: list[TimelineClip],
    clip_input_map: dict[str, int],
    resolved: dict[str, ResolvedClipMedia],
    profile: RenderProfile,
    total_duration_ms: int,
    project_id: str | None = None,
) -> tuple[list[str], str | None]:
    """Build FFmpeg filter_complex fragments for audio mixing. Returns (filters, output_label)."""
    active_tracks = compute_active_audio_tracks(tracks)
    track_map = {t.id: t for t in tracks}
    duck_expr: str | None = None
    if project_id:
        try:
            duck_settings = get_ducking_settings(project_id)
            duck_expr = build_ducking_gain_expr(duck_settings)
        except Exception:
            duck_expr = None

    audio_labels: list[str] = []
    filters: list[str] = []

    for idx, clip in enumerate(clips):
        if clip.track_id not in active_tracks:
            continue
        info = resolved.get(clip.id)
        if not info or not info.has_audio:
            continue
        track = track_map.get(clip.track_id)
        track_gain = float(track.gain) if track else 1.0
        vol = float(clip.effects.get("volume", 1.0)) * track_gain
        if vol <= 0.0:
            continue

        in_idx = clip_input_map[clip.id]
        in_s = ms_to_sec_str(clip.source_in_ms)
        out_s = ms_to_sec_str(clip.source_out_ms)
        label = f"a{idx}"

        chain: list[str] = [
            f"atrim=start={in_s}:end={out_s}",
            "asetpts=PTS-STARTPTS",
        ]
        chain.extend(build_atempo_chain(clip.playback_speed))
        chain.append("aformat=sample_rates=44100:channel_layouts=stereo")

        kfs = clip.effects.get("volume_keyframes")
        if kfs:
            vol_expr = build_volume_expression(kfs, base_volume=vol)
            if vol_expr:
                chain.append(f"volume='{vol_expr}':eval=frame")
        elif abs(vol - 1.0) > 1e-3:
            chain.append(f"volume={vol:.3f}")

        fade_in_ms = int(clip.effects.get("audio_fade_in_ms") or clip.effects.get("fade_in_ms") or 0)
        fade_out_ms = int(clip.effects.get("audio_fade_out_ms") or clip.effects.get("fade_out_ms") or 0)
        if fade_in_ms > 0:
            chain.append(f"afade=t=in:st=0:d={ms_to_sec_str(min(fade_in_ms, clip.duration_ms))}")
        if fade_out_ms > 0:
            fo_dur = min(fade_out_ms, clip.duration_ms)
            fo_start = max(0, clip.duration_ms - fo_dur)
            chain.append(f"afade=t=out:st={ms_to_sec_str(fo_start)}:d={ms_to_sec_str(fo_dur)}")

        if clip.timeline_start_ms > 0:
            delay = int(clip.timeline_start_ms)
            chain.append(f"adelay={delay}|{delay}")

        # Apply smooth ducking envelope on music tracks after timeline positioning
        if duck_expr and track and _is_music_track(track):
            chain.append(f"volume='{duck_expr}':eval=frame")

        filters.append(f"[{in_idx}:a]" + ",".join(chain) + f"[{label}]")
        audio_labels.append(label)

    if not audio_labels:
        return [], None

    if len(audio_labels) == 1:
        mix_src = f"[{audio_labels[0]}]"
    else:
        joined = "".join(f"[{lbl}]" for lbl in audio_labels)
        filters.append(
            f"{joined}amix=inputs={len(audio_labels)}:duration=longest:dropout_transition=0:normalize=0[amixed]"
        )
        mix_src = "[amixed]"

    # Pad/trim to match master timeline duration & apply limiter to prevent clipping
    dur_s = ms_to_sec_str(total_duration_ms)
    post = [f"apad=whole_dur={dur_s}", f"atrim=duration={dur_s}", "alimiter=limit=0.95"]
    if profile.target_loudness_lufs is not None:
        post.append(f"loudnorm=I={profile.target_loudness_lufs:.1f}:TP=-1.5:LRA=11")
    filters.append(f"{mix_src}" + ",".join(post) + "[aout]")
    return filters, "[aout]"

