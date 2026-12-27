"""Convenience wrapper for fast low-resolution preview renders."""

from __future__ import annotations

from app.engines.rendering.models import RenderProfile, resolve_render_profile


def preview_profile() -> RenderProfile:
    return resolve_render_profile("preview")

