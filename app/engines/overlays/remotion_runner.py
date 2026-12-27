"""Controlled Python -> Remotion subprocess runner (no arbitrary shell commands)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

from app.engines.overlays.cache_manager import cache_path_for_key, compute_overlay_cache_key
from app.engines.overlays.models import OverlaySpec
from app.utils.binaries import (
    get_missing_remotion_message,
    resolve_ffprobe,
    resolve_node,
    resolve_remotion_dir,
)

CancelCheck = Callable[[], bool]


def _get_remotion_paths() -> tuple[Path, Path]:
    remotion_dir = resolve_remotion_dir()
    return remotion_dir, remotion_dir / "src" / "render" / "render_cli.mjs"


def remotion_available() -> bool:
    remotion_dir, remotion_cli = _get_remotion_paths()
    return (
        resolve_node() is not None
        and remotion_cli.is_file()
        and (remotion_dir / "node_modules" / "remotion").is_dir()
    )


def verify_alpha_channel(media_path: Path) -> tuple[bool, str | None]:
    """Use FFprobe to verify the rendered overlay actually carries an alpha pixel format."""
    if not media_path.is_file() or media_path.stat().st_size == 0:
        return False, None
    ffprobe = resolve_ffprobe() or "ffprobe"
    proc = subprocess.run(
        [
            ffprobe, "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=pix_fmt,codec_name:stream_tags=alpha_mode",
            "-of", "json",
            str(media_path),
        ],
        capture_output=True, text=True, timeout=20,
    )
    if proc.returncode != 0:
        return False, None
    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams") or []
    if not streams:
        return False, None
    s = streams[0]
    pix_fmt = s.get("pix_fmt") or ""
    alpha_mode = (s.get("tags") or {}).get("alpha_mode")
    has_alpha = ("yuva" in pix_fmt) or ("rgba" in pix_fmt) or (str(alpha_mode) == "1")
    return has_alpha, pix_fmt


def render_overlay_asset(
    overlay: OverlaySpec,
    width: int,
    height: int,
    fps: int,
    work_dir: Path,
    codec: str = "vp8",
    use_cache: bool = True,
    timeout_sec: int = 180,
    cancel_check: CancelCheck | None = None,
) -> Path:
    """Render one OverlaySpec to a transparent WebM asset via Remotion with safe caching."""
    if not remotion_available():
        raise RuntimeError(get_missing_remotion_message())

    remotion_dir, remotion_cli = _get_remotion_paths()
    cancelled = cancel_check or (lambda: False)
    key = compute_overlay_cache_key(overlay, width, height, fps, codec=codec)
    ext = ".mov" if codec == "prores" else ".webm"
    cached = cache_path_for_key(key, ext=ext)
    if use_cache and cached.is_file() and cached.stat().st_size > 0:
        return cached

    work_dir.mkdir(parents=True, exist_ok=True)
    props_path = work_dir / f"overlay_{overlay.id[:8]}.json"
    out_path = work_dir / f"overlay_{overlay.id[:8]}{ext}"

    props = {
        "width": int(width),
        "height": int(height),
        "fps": int(fps),
        "duration_ms": int(overlay.duration_ms),
        "overlay": overlay.model_dump(),
    }
    props_path.write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")

    node = resolve_node() or "node"
    cmd = [node, str(remotion_cli), "--config", str(props_path), "--output", str(out_path), "--codec", codec]

    proc = subprocess.Popen(
        cmd,
        cwd=str(remotion_dir),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    err_buf: list[str] = []

    def _drain(stream) -> None:
        if stream is None:
            return
        for line in stream:
            err_buf.append(line)
            if len(err_buf) > 200:
                err_buf.pop(0)

    t_out = threading.Thread(target=_drain, args=(proc.stdout,), daemon=True)
    t_err = threading.Thread(target=_drain, args=(proc.stderr,), daemon=True)
    t_out.start()
    t_err.start()

    start_t = time.monotonic()
    try:
        while proc.poll() is None:
            if cancelled():
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                raise InterruptedError("Overlay render cancelled by user.")
            if (time.monotonic() - start_t) > timeout_sec:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                raise TimeoutError(f"Remotion overlay render timed out after {timeout_sec}s.")
            time.sleep(0.1)
        t_out.join(timeout=2.0)
        t_err.join(timeout=2.0)
    finally:
        if proc.stdout:
            proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()

    if proc.returncode != 0 or not out_path.is_file() or out_path.stat().st_size == 0:
        raise RuntimeError(f"Remotion exited with code {proc.returncode}: {''.join(err_buf)[-500:]}")

    has_alpha, pix_fmt = verify_alpha_channel(out_path)
    if not has_alpha:
        raise RuntimeError(f"Rendered overlay lacks alpha channel (pix_fmt={pix_fmt}).")

    if use_cache:
        shutil.copy2(out_path, cached)
        return cached
    return out_path

