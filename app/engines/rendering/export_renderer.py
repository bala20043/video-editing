"""Convenience wrapper for standard and high-quality final export renders."""

from __future__ import annotations

from app.engines.rendering.models import RenderProfile, StartRenderRequest, resolve_render_profile


def export_profile(req: StartRenderRequest) -> RenderProfile:
    return resolve_render_profile(
        preset=req.preset,
        overrides={
            "width": req.width,
            "height": req.height,
            "fps": req.fps,
            "video_bitrate": req.video_bitrate,
            "audio_bitrate": req.audio_bitrate,
            "target_loudness_lufs": req.target_loudness_lufs,
        },
    )

