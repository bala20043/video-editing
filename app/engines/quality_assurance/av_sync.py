"""Audio/video stream start-time & duration synchronization checker."""

from __future__ import annotations

import uuid
from typing import Any

from app.engines.quality_assurance.models import QAFinding, QAThresholds


def check_av_sync(
    probe: dict[str, Any],
    thresholds: QAThresholds,
) -> tuple[list[QAFinding], bool]:
    """Return (findings, is_inconclusive)."""
    v = probe.get("video_stream")
    a = probe.get("audio_stream")
    if not v or not a:
        return [], True

    findings: list[QAFinding] = []
    try:
        v_start = float(v.get("start_time") or 0.0)
        a_start = float(a.get("start_time") or 0.0)
        start_diff_ms = int(round(abs(v_start - a_start) * 1000))
        if start_diff_ms > thresholds.av_sync_tolerance_ms:
            findings.append(
                QAFinding(
                    id=str(uuid.uuid4()),
                    category="synchronization",
                    severity="warning",
                    code="AV_START_OFFSET",
                    message=f"Audio/video start-time offset is {start_diff_ms} ms (tolerance: {thresholds.av_sync_tolerance_ms} ms).",
                    recommended_action="Re-mux with aligned timestamps.",
                )
            )

        v_dur_raw = v.get("duration")
        a_dur_raw = a.get("duration")
        if v_dur_raw is not None and a_dur_raw is not None:
            dur_diff_ms = int(round(abs(float(v_dur_raw) - float(a_dur_raw)) * 1000))
            if dur_diff_ms > thresholds.av_sync_tolerance_ms:
                findings.append(
                    QAFinding(
                        id=str(uuid.uuid4()),
                        category="synchronization",
                        severity="warning",
                        code="AV_DURATION_MISMATCH",
                        message=f"Audio/video duration mismatch is {dur_diff_ms} ms (v={float(v_dur_raw):.3f}s, a={float(a_dur_raw):.3f}s).",
                        recommended_action="Trim or pad shorter stream to match.",
                    )
                )
        else:
            return findings, True
    except (TypeError, ValueError):
        return findings, True

    return findings, False

