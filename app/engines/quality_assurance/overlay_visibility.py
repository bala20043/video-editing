"""Overlay & subtitle integrity checks (honest about OCR unavailability)."""

from __future__ import annotations

import uuid

from app.engines.overlays.models import OverlaySpec
from app.engines.quality_assurance.models import QAFinding


def check_overlays_and_subtitles(
    overlays: list[OverlaySpec],
    export_duration_ms: int,
) -> tuple[list[QAFinding], bool]:
    """Validate overlay/subtitle bounds & text preservation. Returns (findings, inconclusive_ocr)."""
    if not overlays:
        return [], False

    findings: list[QAFinding] = []
    for ov in overlays:
        end_ms = ov.start_ms + ov.duration_ms
        if export_duration_ms > 0 and end_ms > export_duration_ms + 300:
            findings.append(
                QAFinding(
                    id=str(uuid.uuid4()),
                    category="overlay_integrity",
                    severity="warning",
                    code="OVERLAY_EXCEEDS_EXPORT",
                    message=f"Overlay '{ov.id}' ends at {end_ms} ms, beyond export duration ({export_duration_ms} ms).",
                    start_ms=ov.start_ms,
                    end_ms=end_ms,
                    recommended_action="Trim overlay duration to fit within export.",
                )
            )
        if ov.overlay_type in ("title", "lower_third") and not (ov.text or "").strip():
            findings.append(
                QAFinding(
                    id=str(uuid.uuid4()),
                    category="overlay_integrity",
                    severity="warning",
                    code="EMPTY_OVERLAY_TEXT",
                    message=f"Overlay '{ov.id}' ({ov.overlay_type}) has empty text content.",
                )
            )
        if ov.overlay_type == "caption":
            for cue in ov.cues:
                if cue.end_ms <= cue.start_ms:
                    findings.append(
                        QAFinding(
                            id=str(uuid.uuid4()),
                            category="overlay_integrity",
                            severity="error",
                            code="INVALID_SUBTITLE_TIMING",
                            message=f"Caption cue #{cue.index} in overlay '{ov.id}' has invalid timing ({cue.start_ms}–{cue.end_ms} ms).",
                        )
                    )
                if not cue.text.strip():
                    findings.append(
                        QAFinding(
                            id=str(uuid.uuid4()),
                            category="overlay_integrity",
                            severity="warning",
                            code="EMPTY_SUBTITLE_CUE",
                            message=f"Caption cue #{cue.index} in overlay '{ov.id}' is empty.",
                        )
                    )

    # Honest note: OCR glyph/readability verification is not enabled in Phase 8
    findings.append(
        QAFinding(
            id=str(uuid.uuid4()),
            category="overlay_integrity",
            severity="info",
            code="VISUAL_OCR_LIMITED",
            message="Metadata and timing checked; automated Tamil/English glyph readability OCR is not enabled in Phase 8.",
        )
    )
    return findings, True

