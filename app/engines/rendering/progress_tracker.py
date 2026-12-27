"""Parse FFmpeg `-progress pipe:1` key=value output into real percentages & ETA."""

from __future__ import annotations

import re
import time

_OUT_TIME_US_RE = re.compile(r"out_time_us=(\d+)")
_OUT_TIME_MS_RE = re.compile(r"out_time_ms=(\d+)")


class RenderProgressParser:
    def __init__(self, total_duration_ms: int) -> None:
        self.total_duration_ms = max(1, int(total_duration_ms))
        self.start_wall = time.monotonic()
        self.last_pct = 0

    def feed_line(self, line: str) -> tuple[int, float | None] | None:
        """Return (percent_0_to_100, eta_seconds_or_None) when a time update is parsed."""
        line = line.strip()
        cur_ms: int | None = None
        m_us = _OUT_TIME_US_RE.match(line)
        if m_us:
            cur_ms = int(m_us.group(1)) // 1000
        else:
            m_ms = _OUT_TIME_MS_RE.match(line)
            if m_ms:
                # Note: FFmpeg reports microseconds under out_time_ms in many builds
                cur_ms = int(m_ms.group(1)) // 1000

        if cur_ms is None:
            return None

        pct = max(0, min(99, int((cur_ms / self.total_duration_ms) * 100)))
        elapsed = time.monotonic() - self.start_wall
        eta: float | None = None
        if pct >= 5 and elapsed > 0.2:
            rate = cur_ms / elapsed
            if rate > 0:
                eta = round(max(0.0, (self.total_duration_ms - cur_ms) / rate), 1)
        self.last_pct = max(self.last_pct, pct)
        return self.last_pct, eta

