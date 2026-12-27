"""Orchestrator for FrameLab Phase 3 Reference Video Intelligence Engine.

Runs sequentially per reference video with bounded memory, explicit stage reporting,
cancellation checks, and temporary frame cleanup only after successful persistence.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Callable

from app.db.database import get_conn
from app.engines.reference_intel.audio_analysis import analyze_audio
from app.engines.reference_intel.caption_analysis import analyze_captions
from app.engines.reference_intel.color_analysis import (
    analyze_colors,
    compute_sample_timestamps,
    extract_sampled_frames,
)
from app.engines.reference_intel.models import PaceThresholds, SourceVideoMetadata
from app.engines.reference_intel.motion_analysis import analyze_motion
from app.engines.reference_intel.profile_builder import build_profile, save_profile
from app.engines.reference_intel.scene_detection import detect_scenes
from app.engines.reference_intel.transition_analysis import analyze_transitions
from app.services.storage import get_job_tmp_dir, resolve_stored_media
from app.utils.files import probe_media, validate_uuid

ProgressCallback = Callable[[int, str, str], None]
CancelCheck = Callable[[], bool]


def _parse_fps(fps_raw: str | None) -> float | None:
    if not fps_raw:
        return None
    if "/" in fps_raw:
        num, _, den = fps_raw.partition("/")
        try:
            d = float(den)
            return round(float(num) / d, 3) if d > 0 else None
        except ValueError:
            return None
    try:
        return round(float(fps_raw), 3)
    except ValueError:
        return None


def _noop_progress(_pct: int, _stage: str, _msg: str) -> None:
    return None


def _noop_cancel() -> bool:
    return False


def analyze_single_video(
    asset_id: str,
    filename: str,
    video_path: Path,
    file_size: int,
    work_dir: Path,
    scene_threshold: float = 10.0,
    pace_thresholds: PaceThresholds | None = None,
    progress_cb: ProgressCallback | None = None,
    cancel_check: CancelCheck | None = None,
) -> dict[str, Any]:
    """Run all lightweight visual & audio analyses on a single reference video file."""
    cb = progress_cb or _noop_progress
    cancelled = cancel_check or _noop_cancel
    warnings: list[str] = []

    if cancelled():
        raise InterruptedError("Cancelled before probing video.")

    cb(15, "probing_video", f"Probing reference video '{filename}' with ffprobe.")
    if not video_path.is_file():
        raise FileNotFoundError(f"Reference video file not found: {filename}")
    meta_dict = probe_media(video_path, role="reference")
    duration_sec = float(meta_dict.get("duration") or 0.0)
    has_audio = bool(meta_dict.get("audio_codec"))

    metadata = SourceVideoMetadata(
        asset_id=asset_id,
        filename=filename,
        duration_sec=round(duration_sec, 3),
        width=meta_dict.get("width"),
        height=meta_dict.get("height"),
        fps=_parse_fps(meta_dict.get("fps")),
        video_codec=meta_dict.get("video_codec"),
        has_audio=has_audio,
        audio_codec=meta_dict.get("audio_codec"),
        sample_rate=meta_dict.get("sample_rate"),
        channels=meta_dict.get("channels"),
        file_size=file_size,
    )

    if duration_sec <= 0:
        warnings.append(f"Video '{filename}' reported zero or unknown duration; some metrics may be incomplete.")

    cb(28, "detecting_scenes", f"Detecting scene cuts in '{filename}' via FFmpeg scdet.")
    scene_stats, editing_pace, scdet_events = detect_scenes(
        video_path,
        duration_sec=duration_sec,
        threshold=scene_threshold,
        thresholds=pace_thresholds,
        cancel_check=cancelled,
    )

    cb(42, "extracting_frames", f"Sampling compact frames from '{filename}'.")
    sample_ts = compute_sample_timestamps(duration_sec, scene_stats.cut_timestamps)
    frames_dir = work_dir / f"frames_{asset_id}"
    sampled_frames = extract_sampled_frames(
        video_path,
        timestamps=sample_ts,
        out_dir=frames_dir,
        max_width=320,
        cancel_check=cancelled,
    )
    frame_paths = [fp for _, fp in sampled_frames]
    if not frame_paths:
        warnings.append(f"No frames could be extracted from '{filename}'.")

    cb(52, "analysing_colours", f"Analysing colour palette and luminance for '{filename}'.")
    color_profile = analyze_colors(frame_paths)

    cb(62, "analysing_transitions", f"Analysing transition evidence for '{filename}'.")
    transition_profile = analyze_transitions(sampled_frames, scene_stats.cut_timestamps, scdet_events)

    cb(70, "analysing_motion", f"Measuring motion intensity across sampled frames of '{filename}'.")
    motion_profile = analyze_motion(sampled_frames)

    cb(80, "analysing_audio", f"Analysing audio loudness, silence, and BPM for '{filename}'.")
    audio_dir = work_dir / f"audio_{asset_id}"
    audio_dir.mkdir(parents=True, exist_ok=True)
    audio_profile = analyze_audio(
        video_path,
        has_audio=has_audio,
        audio_duration_sec=duration_sec if duration_sec > 0 else None,
        tmp_dir=audio_dir,
        cancel_check=cancelled,
    )
    warnings.extend(audio_profile.warnings)

    cb(88, "analysing_captions", f"Estimating caption regions in '{filename}'.")
    caption_profile = analyze_captions(frame_paths)

    return {
        "metadata": metadata,
        "scene_stats": scene_stats,
        "editing_pace": editing_pace,
        "color_profile": color_profile,
        "transition_profile": transition_profile,
        "motion_profile": motion_profile,
        "audio_profile": audio_profile,
        "caption_profile": caption_profile,
        "warnings": warnings,
    }


def run_reference_analysis(
    job_id: str,
    project_id: str,
    asset_ids: list[str],
    profile_name: str = "",
    scene_threshold: float = 10.0,
    progress_cb: ProgressCallback | None = None,
    cancel_check: CancelCheck | None = None,
) -> dict[str, Any]:
    """Execute the full Reference Video Intelligence job pipeline."""
    cb = progress_cb or _noop_progress
    cancelled = cancel_check or _noop_cancel

    cb(5, "validating_reference", "Validating project and reference video assets.")
    pid = validate_uuid(project_id, "project_id")
    if not asset_ids:
        raise ValueError("At least one reference asset_id is required.")

    assets: list[dict[str, Any]] = []
    with get_conn() as conn:
        proj = conn.execute("SELECT id FROM projects WHERE id = ?", (pid,)).fetchone()
        if not proj:
            raise ValueError("Project not found.")
        for raw_aid in asset_ids:
            aid = validate_uuid(raw_aid, "asset_id")
            row = conn.execute(
                "SELECT id, original_filename, storage_path, file_size, role FROM media_assets WHERE id = ? AND project_id = ?",
                (aid, pid),
            ).fetchone()
            if not row:
                raise ValueError(f"Asset '{aid}' not found in project.")
            if row["role"] != "reference":
                raise ValueError(f"Asset '{aid}' has role '{row['role']}'; expected 'reference'.")
            assets.append(dict(row))

    if cancelled():
        raise InterruptedError("Cancelled before starting analysis.")

    tmp_dir = get_job_tmp_dir(job_id)
    results: list[dict[str, Any]] = []

    for idx, asset in enumerate(assets):
        if cancelled():
            raise InterruptedError("Cancelled during sequential reference analysis.")
        video_path = resolve_stored_media(asset["storage_path"])
        base_pct = int((idx / len(assets)) * 85)
        span = max(1, int(85 / len(assets)))

        def _scaled_cb(pct: int, stage: str, msg: str, _base: int = base_pct, _span: int = span) -> None:
            mapped = min(90, max(5, _base + int((pct / 100.0) * _span)))
            cb(mapped, stage, msg)

        res = analyze_single_video(
            asset_id=asset["id"],
            filename=asset["original_filename"],
            video_path=video_path,
            file_size=int(asset["file_size"]),
            work_dir=tmp_dir,
            scene_threshold=scene_threshold,
            progress_cb=_scaled_cb,
            cancel_check=cancelled,
        )
        results.append(res)

    cb(93, "building_profile", "Building validated ReferenceStyleProfile.")
    profile = build_profile(
        project_id=pid,
        profile_name=profile_name,
        per_video_results=results,
    )

    cb(97, "saving_profile", "Saving ReferenceStyleProfile to disk and database.")
    saved = save_profile(profile)

    # Clean up temporary analysis frames ONLY after successful analysis & profile persistence
    try:
        if tmp_dir.is_dir():
            shutil.rmtree(tmp_dir, ignore_errors=True)
    except Exception:
        pass

    return {
        "placeholder": False,
        "profile_id": saved.profile_id,
        "profile_name": saved.profile_name,
        "storage_path": saved.storage_path,
        "source_asset_ids": saved.source_asset_ids,
        "editing_pace": saved.editing_pace.classification,
        "overall_confidence": saved.confidence_scores.overall,
    }

