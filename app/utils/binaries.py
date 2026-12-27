"""Centralized resolution for external binaries (FFmpeg, FFprobe, Node) and Remotion runtime."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from app import config


def _resources_dir() -> Path | None:
    """When running as PyInstaller resources/backend/FrameLabBackend.exe, return resources/."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent.parent
    return None


def _resolve_tool(name: str, env_var: str) -> str | None:
    env_val = (os.environ.get(env_var) or "").strip()
    if env_val and Path(env_val).is_file():
        return str(Path(env_val).resolve())

    res = _resources_dir()
    if res is not None:
        exe_name = f"{name}.exe" if os.name == "nt" else name
        bundled = res / "bin" / exe_name
        if bundled.is_file():
            return str(bundled.resolve())

    return shutil.which(name)


def resolve_ffmpeg() -> str | None:
    return _resolve_tool("ffmpeg", "FRAMELAB_FFMPEG_PATH")


def resolve_ffprobe() -> str | None:
    return _resolve_tool("ffprobe", "FRAMELAB_FFPROBE_PATH")


def resolve_node() -> str | None:
    return _resolve_tool("node", "FRAMELAB_NODE_PATH")


def resolve_remotion_dir() -> Path:
    env_val = (os.environ.get("FRAMELAB_REMOTION_DIR") or "").strip()
    if env_val:
        return Path(env_val).resolve()

    res = _resources_dir()
    if res is not None:
        bundled = res / "remotion"
        if bundled.is_dir():
            return bundled.resolve()

    return (config.REPO_ROOT / "remotion").resolve()


def get_missing_ffmpeg_message() -> str:
    return (
        "FFmpeg/FFprobe executable not found. Install FFmpeg (e.g. `winget install Gyan.FFmpeg`) "
        "and ensure it is on PATH, or place licensed binaries in `resources/bin/`, "
        "or set `FRAMELAB_FFMPEG_PATH` / `FRAMELAB_FFPROBE_PATH`."
    )


def get_missing_remotion_message() -> str:
    return (
        "Remotion overlay runtime is unavailable. Ensure Node.js is installed (or bundled in `resources/bin/node.exe`) "
        "and `remotion/node_modules` contains `remotion` and `@remotion/cli`."
    )


def get_dependency_status() -> dict[str, object]:
    ffmpeg = resolve_ffmpeg()
    ffprobe = resolve_ffprobe()
    node = resolve_node()
    remotion_dir = resolve_remotion_dir()
    remotion_ready = (
        node is not None
        and (remotion_dir / "src" / "render" / "render_cli.mjs").is_file()
        and (remotion_dir / "node_modules" / "remotion").is_dir()
    )
    return {
        "ffmpeg_available": ffmpeg is not None,
        "ffmpeg_path": ffmpeg,
        "ffprobe_available": ffprobe is not None,
        "ffprobe_path": ffprobe,
        "node_available": node is not None,
        "node_path": node,
        "remotion_available": remotion_ready,
        "remotion_dir": str(remotion_dir),
    }

