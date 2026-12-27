"""Orchestrator & persistence for FrameLab Phase 4 Raw Footage Intelligence Engine."""

from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path
from typing import Any, Callable

from app import config
from app.db.database import get_conn, utc_now
from app.engines.footage_intel import ENGINE_VERSION
from app.engines.footage_intel.audio_analysis import analyze_footage_audio
from app.engines.footage_intel.duplicate_detection import detect_duplicates
from app.engines.footage_intel.models import (
    FootageAnalysisProfile,
    FootageConfidenceScores,
    FootageSceneSummary,
    RawVideoMetadata,
    ShotInfo,
)
from app.engines.footage_intel.quality_analysis import analyze_quality
from app.engines.footage_intel.scene_analysis import analyze_footage_scenes
from app.engines.footage_intel.video_probe import probe_raw_video
from app.engines.reference_intel.color_analysis import compute_sample_timestamps, extract_sampled_frames
from app.engines.reference_intel.motion_analysis import analyze_motion
from app.services.storage import get_job_tmp_dir, resolve_stored_media
from app.utils.files import ensure_within, validate_uuid

ProgressCallback = Callable[[int, str, str], None]
CancelCheck = Callable[[], bool]


def _noop_progress(_pct: int, _stage: str, _msg: str) -> None:
    return None


def _noop_cancel() -> bool:
    return False


def _enrich_shots(
    shots: list[ShotInfo],
    frame_metrics: list[dict[str, float]],
    motion_segments: list[Any],
) -> None:
    """Attach sampled frame brightness/contrast/blur and motion hints to each shot."""
    for shot in shots:
        in_frames = [fm for fm in frame_metrics if shot.start_sec <= fm["time"] <= shot.end_sec]
        if not in_frames and frame_metrics:
            # Nearest sampled frame fallback
            nearest = min(frame_metrics, key=lambda fm: abs(fm["time"] - (shot.start_sec + shot.end_sec) / 2.0))
            in_frames = [nearest]

        if in_frames:
            avg_b = sum(f["brightness"] for f in in_frames) / len(in_frames)
            avg_c = sum(f["contrast"] for f in in_frames) / len(in_frames)
            avg_blur = sum(f["blur_score"] for f in in_frames) / len(in_frames)
            shot.brightness = round(avg_b, 4)
            shot.contrast = round(avg_c, 4)
            shot.blur_score = round(avg_blur, 2)
            if avg_b < 0.12:
                shot.issues.append("possible_underexposure")
            elif avg_b > 0.88:
                shot.issues.append("possible_overexposure")
            if avg_blur < 25.0 and avg_c > 0.12:
                shot.issues.append("possible_blur")

        in_motion = [m for m in motion_segments if m.start_sec <= shot.end_sec and m.end_sec >= shot.start_sec]
        if in_motion:
            cats = [m.category for m in in_motion]
            if "high" in cats:
                shot.motion_category = "high"
                shot.possible_camera_movement = "possible_movement"
            elif "moderate" in cats:
                shot.motion_category = "moderate"
                shot.possible_camera_movement = "possible_movement"
            elif all(c == "static" for c in cats):
                shot.motion_category = "static"
                shot.possible_camera_movement = "static"
            else:
                shot.motion_category = "low"
                shot.possible_camera_movement = "uncertain"

        if "possible_underexposure" in shot.issues or "possible_overexposure" in shot.issues:
            shot.quality_flag = "poor"
        elif "possible_blur" in shot.issues:
            shot.quality_flag = "acceptable"
        elif shot.brightness is not None:
            shot.quality_flag = "good"
        else:
            shot.quality_flag = "uncertain"


def save_footage_profile(profile: FootageAnalysisProfile) -> FootageAnalysisProfile:
    pid = validate_uuid(profile.project_id, "project_id")
    prof_id = validate_uuid(profile.profile_id, "profile_id")
    dest_dir = ensure_within(config.PROJECTS_ROOT, config.PROJECTS_ROOT / pid / "footage_profiles")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = ensure_within(dest_dir, dest_dir / f"{prof_id}.json")
    rel_path = dest.relative_to(config.DATA_ROOT).as_posix()

    stored = profile.model_copy(update={"storage_path": rel_path})
    payload_str = json.dumps(stored.model_dump(), indent=2)
    dest.write_text(payload_str, encoding="utf-8")

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO footage_profiles (id, project_id, profile_name, source_asset_ids_json, storage_path, profile_json, engine_version, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              profile_name = excluded.profile_name,
              storage_path = excluded.storage_path,
              profile_json = excluded.profile_json,
              updated_at = excluded.updated_at
            """,
            (
                prof_id,
                pid,
                stored.profile_name,
                json.dumps(stored.source_asset_ids),
                rel_path,
                payload_str,
                stored.engine_version,
                stored.created_at,
                stored.updated_at,
            ),
        )
    return stored


def load_footage_profile(profile_id: str) -> FootageAnalysisProfile | None:
    prof_id = validate_uuid(profile_id, "profile_id")
    with get_conn() as conn:
        row = conn.execute("SELECT profile_json FROM footage_profiles WHERE id = ?", (prof_id,)).fetchone()
    if not row:
        return None
    return FootageAnalysisProfile.model_validate(json.loads(row["profile_json"]))


def list_footage_profiles(project_id: str | None = None, limit: int = 50) -> list[FootageAnalysisProfile]:
    bounded = max(1, min(200, int(limit)))
    with get_conn() as conn:
        if project_id:
            pid = validate_uuid(project_id, "project_id")
            rows = conn.execute(
                "SELECT profile_json FROM footage_profiles WHERE project_id = ? ORDER BY updated_at DESC LIMIT ?",
                (pid, bounded),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT profile_json FROM footage_profiles ORDER BY updated_at DESC LIMIT ?",
                (bounded,),
            ).fetchall()
    return [FootageAnalysisProfile.model_validate(json.loads(r["profile_json"])) for r in rows]


def run_footage_analysis(
    job_id: str,
    project_id: str,
    asset_ids: list[str] | None = None,
    profile_name: str = "",
    scene_threshold: float = 10.0,
    progress_cb: ProgressCallback | None = None,
    cancel_check: CancelCheck | None = None,
) -> dict[str, Any]:
    """Analyse one or more raw footage assets sequentially, detect duplicates & persist profile."""
    cb = progress_cb or _noop_progress
    cancelled = cancel_check or _noop_cancel

    cb(5, "validating_footage", "Validating project and raw footage assets.")
    pid = validate_uuid(project_id, "project_id")

    assets: list[dict[str, Any]] = []
    with get_conn() as conn:
        proj = conn.execute("SELECT id FROM projects WHERE id = ?", (pid,)).fetchone()
        if not proj:
            raise ValueError("Project not found.")
        if asset_ids:
            for raw_aid in asset_ids:
                aid = validate_uuid(raw_aid, "asset_id")
                row = conn.execute(
                    "SELECT id, original_filename, storage_path, file_size, role FROM media_assets WHERE id = ? AND project_id = ?",
                    (aid, pid),
                ).fetchone()
                if not row:
                    raise ValueError(f"Asset '{aid}' not found in project.")
                if row["role"] != "raw":
                    raise ValueError(f"Asset '{aid}' has role '{row['role']}'; expected 'raw'.")
                assets.append(dict(row))
        else:
            rows = conn.execute(
                "SELECT id, original_filename, storage_path, file_size, role FROM media_assets WHERE project_id = ? AND role = 'raw' ORDER BY created_at ASC",
                (pid,),
            ).fetchall()
            assets = [dict(r) for r in rows]

    if not assets:
        raise ValueError("No raw footage assets found to analyse in this project.")

    tmp_dir = get_job_tmp_dir(job_id)
    metadata_list: list[RawVideoMetadata] = []
    scene_summaries: list[FootageSceneSummary] = []
    all_shots: list[ShotInfo] = []
    quality_list = []
    audio_list = []
    rep_frames: dict[str, list[Path]] = {}
    warnings: list[str] = []

    for idx, asset in enumerate(assets):
        if cancelled():
            raise InterruptedError("Cancelled during raw footage analysis.")

        video_path = resolve_stored_media(asset["storage_path"])
        aid = asset["id"]
        fname = asset["original_filename"]
        base_pct = int((idx / len(assets)) * 80) + 5
        span = max(1, int(80 / len(assets)))

        cb(base_pct + int(span * 0.1), "probing_footage", f"Probing raw video '{fname}'.")
        meta = probe_raw_video(aid, fname, video_path, file_size=int(asset["file_size"]))
        metadata_list.append(meta)

        cb(base_pct + int(span * 0.25), "analysing_scenes", f"Detecting scenes and shots in '{fname}'.")
        sc_sum, shots = analyze_footage_scenes(
            aid, video_path, meta.duration_sec, scene_threshold=scene_threshold, cancel_check=cancelled
        )
        scene_summaries.append(sc_sum)

        cb(base_pct + int(span * 0.45), "sampling_frames", f"Sampling compact frames from '{fname}'.")
        sample_ts = compute_sample_timestamps(meta.duration_sec, sc_sum.cut_timestamps, max_even=10, max_scene_bonus=4)
        frames_dir = tmp_dir / f"frames_{aid}"
        sampled = extract_sampled_frames(video_path, sample_ts, frames_dir, max_width=320, cancel_check=cancelled)
        frame_paths = [fp for _, fp in sampled]
        rep_frames[aid] = frame_paths

        cb(base_pct + int(span * 0.6), "analysing_quality", f"Analysing quality heuristics for '{fname}'.")
        qual, frame_metrics = analyze_quality(aid, video_path, meta.duration_sec, sampled, cancel_check=cancelled)
        quality_list.append(qual)

        motion_prof = analyze_motion(sampled)
        _enrich_shots(shots, frame_metrics, motion_prof.segments)
        all_shots.extend(shots)

        cb(base_pct + int(span * 0.8), "analysing_audio", f"Analysing audio stream for '{fname}'.")
        aud_dir = tmp_dir / f"audio_{aid}"
        aud_dir.mkdir(parents=True, exist_ok=True)
        aud = analyze_footage_audio(
            aid, video_path, meta.has_audio, meta.duration_sec if meta.duration_sec > 0 else None, aud_dir, cancel_check=cancelled
        )
        audio_list.append(aud)
        warnings.extend(aud.warnings)

    cb(88, "detecting_duplicates", "Checking exact and near-duplicate footage.")
    duplicates = detect_duplicates(metadata_list, rep_frames)

    conf = FootageConfidenceScores(
        metadata=1.0,
        scene_analysis=0.78 if metadata_list else 0.0,
        quality_analysis=round(sum(q.confidence for q in quality_list) / len(quality_list), 3) if quality_list else 0.0,
        audio_analysis=0.78 if any(a.has_audio for a in audio_list) else 0.0,
        duplicate_detection=0.9 if duplicates else 0.75,
    )
    active = [conf.metadata, conf.scene_analysis, conf.quality_analysis, conf.duplicate_detection]
    if any(a.has_audio for a in audio_list):
        active.append(conf.audio_analysis)
    conf.overall = round(sum(active) / len(active), 3)

    now = utc_now()
    final_name = (profile_name or "").strip() or f"Footage Profile ({len(assets)} clip{'s' if len(assets) != 1 else ''})"
    profile = FootageAnalysisProfile(
        profile_id=str(uuid.uuid4()),
        project_id=pid,
        profile_name=final_name,
        source_asset_ids=[m.asset_id for m in metadata_list],
        video_metadata=metadata_list,
        scene_summaries=scene_summaries,
        shots=all_shots,
        quality_analyses=quality_list,
        audio_analyses=audio_list,
        duplicates=duplicates,
        analysis_warnings=warnings,
        confidence_scores=conf,
        engine_version=ENGINE_VERSION,
        created_at=now,
        updated_at=now,
    )

    cb(95, "saving_profile", "Saving FootageAnalysisProfile to disk and database.")
    saved = save_footage_profile(profile)

    # Clean up temporary analysis frames ONLY after successful persistence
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
        "total_shots": len(saved.shots),
        "duplicate_count": len(saved.duplicates),
        "overall_confidence": saved.confidence_scores.overall,
    }

