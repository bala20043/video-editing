"""Deterministic SHA-256 cache keys for rendered transparent Remotion overlay assets."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app import config
from app.engines.overlays.models import OverlaySpec
from app.utils.files import ensure_within


def compute_overlay_cache_key(
    overlay: OverlaySpec,
    width: int,
    height: int,
    fps: int,
    codec: str = "vp8",
) -> str:
    """Hash every rendering-relevant property so edits always invalidate stale cache."""
    payload = {
        "overlay": overlay.model_dump(exclude={"created_at", "updated_at"}),
        "width": int(width),
        "height": int(height),
        "fps": int(fps),
        "codec": codec,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def cache_path_for_key(cache_key: str, ext: str = ".webm") -> Path:
    cache_dir = config.DATA_ROOT / "overlay_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return ensure_within(cache_dir, cache_dir / f"{cache_key}{ext}")

