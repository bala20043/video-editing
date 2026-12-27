"""Optional, resource-controlled speech transcription gate (Whisper NOT loaded automatically)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app import config


def whisper_available() -> bool:
    return (config.REPO_ROOT / "models" / "whisper" / "base.pt").is_file()


def transcribe_optional(video_path: Path, enable_whisper: bool = False) -> dict[str, Any]:
    """Never loads Whisper unless explicitly requested via `enable_whisper=True`."""
    if not enable_whisper:
        return {
            "enabled": False,
            "available": whisper_available(),
            "text": None,
            "segments": [],
            "note": "Whisper transcription is opt-in to protect system RAM (~6 GB target).",
        }
    if not whisper_available():
        return {
            "enabled": True,
            "available": False,
            "text": None,
            "segments": [],
            "note": "Local Whisper base.pt model not found.",
        }
    return {
        "enabled": True,
        "available": True,
        "text": None,
        "segments": [],
        "note": "On-demand Whisper transcription is deferred to the captioning pipeline phase.",
    }

