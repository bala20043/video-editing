"""Safe FFmpeg subprocess runner with real progress streaming & cooperative cancellation."""

from __future__ import annotations

import subprocess
import threading
import time
from typing import Callable

from app.engines.rendering.progress_tracker import RenderProgressParser

ProgressCallback = Callable[[int, str, str, float | None], None]
CancelCheck = Callable[[], bool]


def run_ffmpeg_with_progress(
    cmd: list[str],
    total_duration_ms: int,
    timeout_sec: int = 900,
    progress_cb: ProgressCallback | None = None,
    cancel_check: CancelCheck | None = None,
) -> tuple[int, str]:
    """Execute FFmpeg via Popen, parsing `-progress pipe:1` with non-blocking stderr drain."""
    parser = RenderProgressParser(total_duration_ms)
    cancelled = cancel_check or (lambda: False)
    start_t = time.monotonic()

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )

    stderr_chunks: list[str] = []

    def _drain_stderr() -> None:
        if proc.stderr is None:
            return
        total_len = 0
        for line in proc.stderr:
            stderr_chunks.append(line)
            total_len += len(line)
            # Keep only recent diagnostics in memory
            while total_len > 12000 and len(stderr_chunks) > 1:
                removed = stderr_chunks.pop(0)
                total_len -= len(removed)

    err_thread = threading.Thread(target=_drain_stderr, daemon=True)
    err_thread.start()

    last_reported = -1
    try:
        assert proc.stdout is not None
        while True:
            if cancelled():
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                raise InterruptedError("Render cancelled by user; FFmpeg process terminated.")

            if (time.monotonic() - start_t) > timeout_sec:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                raise TimeoutError(f"FFmpeg render timed out after {timeout_sec}s.")

            line = proc.stdout.readline()
            if not line:
                if proc.poll() is not None:
                    break
                time.sleep(0.05)
                continue

            parsed = parser.feed_line(line)
            if parsed and progress_cb:
                pct, eta = parsed
                if pct >= last_reported + 5 or pct == 99:
                    last_reported = pct
                    progress_cb(pct, "rendering_video", f"Encoding output ({pct}%)", eta)

        proc.wait(timeout=10)
        err_thread.join(timeout=2.0)
        stderr = "".join(stderr_chunks)[-4000:]
        return int(proc.returncode or 0), stderr
    except Exception:
        if proc.poll() is None:
            proc.kill()
        raise
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
        if proc.stderr is not None:
            proc.stderr.close()

