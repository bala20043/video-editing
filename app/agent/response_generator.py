"""Honest response generator summarizing real agent execution results."""

from __future__ import annotations

from typing import Any

from app.agent.models import ExecutionMode
from app.engines.reference_intel.models import ReferenceStyleProfile


def format_reference_analysis_report(profile: ReferenceStyleProfile) -> str:
    """Build a clear, factual, data-backed reference-only analysis report (Sections A–H)."""
    lines: list[str] = [
        f"Reference Video Style Analysis Report — {profile.profile_name}",
        f"(Profile ID: {profile.profile_id})",
        "",
    ]

    # A. Video information (detected facts)
    lines.append("A. Video Information (Detected)")
    if profile.video_metadata:
        for meta in profile.video_metadata:
            res = f"{meta.width}x{meta.height}" if meta.width and meta.height else "unknown"
            fps = f"{meta.fps:g} fps" if meta.fps is not None else "unknown fps"
            audio = "yes" if meta.has_audio else "no"
            lines.append(
                f"- {meta.filename}: {meta.duration_sec:.2f}s | {res} | {fps} | audio={audio}"
            )
    else:
        lines.append("- No video metadata available.")

    # B. Editing pace
    sc = profile.scene_statistics
    pace = profile.editing_pace
    avg_dur = f"{sc.average_scene_duration_sec:.2f}s" if sc.average_scene_duration_sec is not None else "unavailable"
    lines.extend([
        "",
        "B. Editing Pace",
        f"- Pace classification (estimate): {pace.classification.replace('_', ' ')} (confidence {pace.confidence:.2f})",
        f"- Detected scenes: {sc.total_scenes} | Cuts: {sc.total_cuts} | Cuts/min: {sc.cuts_per_minute:.1f}",
        f"- Average scene duration: {avg_dur}",
    ])

    # C. Visual style
    col = profile.colour_profile
    palette = ", ".join(f"{c.hex} ({c.share * 100:.0f}%)" for c in col.dominant_palette[:5]) or "unavailable"
    bright = f"{col.average_brightness:.2f}" if col.average_brightness is not None else "unavailable"
    contrast = f"{col.contrast_estimate:.2f}" if col.contrast_estimate is not None else "unavailable"
    sat = f"{col.saturation_estimate:.2f}" if col.saturation_estimate is not None else "unavailable"
    lines.extend([
        "",
        "C. Visual Style (Heuristic from Sampled Frames)",
        f"- Dominant colour palette: {palette}",
        f"- Colour tone tendency: {col.warm_cool_tendency} (warmth score {col.warmth_score:+.2f})",
        f"- Brightness: {bright} | Contrast: {contrast} | Saturation: {sat}",
    ])

    # D. Transitions
    tr = profile.transition_profile
    lines.extend([
        "",
        "D. Transitions",
        f"- Dominant transition: {tr.dominant_transition.replace('_', ' ')}",
        f"- Abrupt cuts: {tr.abrupt_cut_count} | Dissolve candidates: {tr.dissolve_candidate_count}",
        f"- Fade-in detected: {'yes' if tr.fade_in_detected else 'no'} | Fade-out detected: {'yes' if tr.fade_out_detected else 'no'}",
    ])
    if tr.candidates:
        sample_ts = ", ".join(
            f"{c.timestamp_sec:.2f}s ({c.transition_type.replace('_', ' ')})" for c in tr.candidates[:6]
        )
        lines.append(f"- Sample timestamps: {sample_ts}")

    # E. Motion
    mot = profile.motion_profile
    avg_mot = f"{mot.average_motion_intensity:.3f}" if mot.average_motion_intensity is not None else "unavailable"
    stat_pct = f"{mot.static_section_ratio * 100:.0f}%" if mot.static_section_ratio is not None else "unavailable"
    high_pct = f"{mot.high_motion_section_ratio * 100:.0f}%" if mot.high_motion_section_ratio is not None else "unavailable"
    static_segs = [s for s in mot.segments if s.category == "static"]
    high_segs = [s for s in mot.segments if s.category == "high"]
    lines.extend([
        "",
        "E. Motion (Frame-Difference Estimate)",
        f"- Average motion intensity: {avg_mot} | Static ratio: {stat_pct} | High-motion ratio: {high_pct}",
    ])
    if static_segs:
        lines.append("- Static sections: " + ", ".join(f"{s.start_sec:.2f}s–{s.end_sec:.2f}s" for s in static_segs[:5]))
    if high_segs:
        lines.append("- High-motion sections: " + ", ".join(f"{s.start_sec:.2f}s–{s.end_sec:.2f}s" for s in high_segs[:5]))

    # F. Text and captions
    cap = profile.caption_profile
    lines.extend([
        "",
        "F. Text & Captions (Heuristic)",
        f"- Text regions detected: {'yes' if cap.text_presence_detected else 'no'} (ratio {cap.text_presence_ratio:.2f})",
        f"- Approx location: {cap.approx_location} | Alignment tendency: {cap.alignment_tendency}",
        f"- Approx text colour: {cap.approx_text_color_hex or 'unavailable'}",
    ])
    if not cap.ocr_available:
        lines.append("- OCR unavailable: exact words, fonts, and text animations cannot be verified.")

    # G. Audio
    aud = profile.audio_profile
    lines.extend(["", "G. Audio"])
    if not aud.has_audio:
        lines.append("- Audio stream: none detected.")
    else:
        lufs = f"{aud.integrated_loudness_lufs:.1f} LUFS" if aud.integrated_loudness_lufs is not None else "unavailable"
        bpm = f"{aud.estimated_bpm:.1f} BPM (confidence {aud.bpm_confidence:.2f})" if aud.estimated_bpm is not None and aud.bpm_confidence is not None else "unavailable"
        lines.append(f"- Audio stream: yes | Integrated loudness: {lufs}")
        lines.append(f"- Silence intervals detected: {len(aud.silence_intervals)}")
        if aud.silence_intervals:
            lines.append("- Silence ranges: " + ", ".join(f"{s.start_sec:.2f}s–{s.end_sec:.2f}s" for s in aud.silence_intervals[:5]))
        lines.append(f"- Estimated BPM: {bpm}")
        if aud.warnings:
            lines.append("- Audio warnings: " + "; ".join(aud.warnings[:3]))

    # H. Final editing-style summary
    tone = col.warm_cool_tendency
    pace_lbl = pace.classification.replace("_", " ")
    audio_note = (
        f"with audio at {aud.integrated_loudness_lufs:.1f} LUFS"
        if aud.has_audio and aud.integrated_loudness_lufs is not None
        else ("with audio present (loudness unavailable)" if aud.has_audio else "without an audio stream")
    )
    lines.extend([
        "",
        "H. Editing-Style Summary",
        f"- Measured facts: {sc.total_scenes} scene(s), {sc.total_cuts} cut(s), {tr.abrupt_cut_count} abrupt cut(s), {audio_note}.",
        f"- Heuristic estimates: {pace_lbl} pacing, {tone} colour tendency, average motion {avg_mot}, "
        f"{'text regions detected' if cap.text_presence_detected else 'no text regions detected'}.",
        "- Unavailable without specialized detectors/OCR: specific camera movements (pan/zoom/tracking), "
        "exact text wording/fonts/animations, specific visual effects, speech transcript, and music genre.",
    ])

    if profile.analysis_warnings:
        lines.append("- Profile warnings: " + "; ".join(profile.analysis_warnings[:4]))

    return "\n".join(lines)


def build_agent_summary(
    instruction: str,
    execution_mode: ExecutionMode,
    step_outputs: list[tuple[str, dict[str, Any]]],
    warnings: list[str] | None = None,
    reference_report: str | None = None,
) -> str:
    header = f"[mode={execution_mode}] Completed request: \"{instruction}\"."
    if reference_report:
        lines = [header, "", reference_report]
        if warnings:
            lines.append("")
            for w in warnings:
                lines.append(f"Note: {w}")
        return "\n".join(lines)

    lines = [header]
    for tool_name, out in step_outputs:
        s = out.get("summary")
        if s:
            lines.append(f"- {tool_name}: {s}")
    if warnings:
        for w in warnings:
            lines.append(f"Note: {w}")
    return "\n".join(lines)
