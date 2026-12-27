"""UTF-8 SRT subtitle parser (supports English, Tamil & mixed Unicode — never invents word timings)."""

from __future__ import annotations

import re

from app.engines.overlays.models import CaptionCue

_TIME_RE = re.compile(r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})")


def _to_ms(h: str, m: str, s: str, ms: str) -> int:
    return (int(h) * 3600 + int(m) * 60 + int(s)) * 1000 + int(ms)


def parse_srt(srt_text: str) -> list[CaptionCue]:
    """Parse standard SRT text into validated integer-ms CaptionCue records."""
    normalized = (srt_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []

    blocks = re.split(r"\n{2,}", normalized)
    cues: list[CaptionCue] = []
    idx = 1

    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip() != ""]
        if not lines:
            continue
        time_line_idx = 0
        if len(lines) >= 2 and lines[0].strip().isdigit():
            time_line_idx = 1
        if time_line_idx >= len(lines):
            continue
        m = _TIME_RE.search(lines[time_line_idx])
        if not m:
            continue
        start_ms = _to_ms(*m.groups()[:4])
        end_ms = _to_ms(*m.groups()[4:])
        if end_ms <= start_ms:
            continue
        text = "\n".join(lines[time_line_idx + 1 :]).strip()
        if not text:
            continue
        cues.append(
            CaptionCue(
                index=idx,
                start_ms=start_ms,
                end_ms=end_ms,
                text=text,
                words=None,  # Honest: SRT does not carry word-level timing
            )
        )
        idx += 1

    return cues

