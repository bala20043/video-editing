"""Aggregate per-video analyses into a validated ReferenceStyleProfile and persist it."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from app import config
from app.db.database import get_conn, utc_now
from app.engines.reference_intel import ENGINE_VERSION
from app.engines.reference_intel.models import (
    AudioProfile,
    CaptionProfile,
    ColorProfile,
    ConfidenceScores,
    EditingPace,
    MotionProfile,
    PaceThresholds,
    PaletteColor,
    ReferenceStyleProfile,
    ReferenceStyleProfilePatch,
    SceneStatistics,
    SourceVideoMetadata,
    TransitionProfile,
)
from app.engines.reference_intel.scene_detection import classify_pace
from app.utils.files import ensure_within, validate_uuid


def _avg_opt(values: list[float | None]) -> float | None:
    clean = [float(v) for v in values if v is not None]
    return round(sum(clean) / len(clean), 4) if clean else None


def build_profile(
    project_id: str,
    profile_name: str,
    per_video_results: list[dict[str, Any]],
    pace_thresholds: PaceThresholds | None = None,
    profile_id: str | None = None,
) -> ReferenceStyleProfile:
    """Combine 1..N reference video analysis results into a single validated ReferenceStyleProfile."""
    if not per_video_results:
        raise ValueError("Cannot build a ReferenceStyleProfile without at least one video analysis result.")

    pid = validate_uuid(project_id, "project_id")
    prof_id = validate_uuid(profile_id, "profile_id") if profile_id else str(uuid.uuid4())
    thresholds = pace_thresholds or PaceThresholds()
    now = utc_now()

    metadata_list: list[SourceVideoMetadata] = [r["metadata"] for r in per_video_results]
    asset_ids = [m.asset_id for m in metadata_list]
    warnings: list[str] = []
    for r in per_video_results:
        warnings.extend(r.get("warnings") or [])

    if len(per_video_results) == 1:
        single = per_video_results[0]
        scene_stats: SceneStatistics = single["scene_stats"]
        pace: EditingPace = single["editing_pace"]
        color_prof: ColorProfile = single["color_profile"]
        trans_prof: TransitionProfile = single["transition_profile"]
        motion_prof: MotionProfile = single["motion_profile"]
        audio_prof: AudioProfile = single["audio_profile"]
        cap_prof: CaptionProfile = single["caption_profile"]
    else:
        # Aggregate scene stats honestly across multiple reference videos
        total_cuts = sum(r["scene_stats"].total_cuts for r in per_video_results)
        total_scenes = sum(r["scene_stats"].total_scenes for r in per_video_results)
        total_dur = sum(m.duration_sec for m in metadata_list)
        avg_dur = round(total_dur / total_scenes, 3) if total_scenes > 0 and total_dur > 0 else None
        all_meds = [r["scene_stats"].median_scene_duration_sec for r in per_video_results if r["scene_stats"].median_scene_duration_sec is not None]
        all_mins = [r["scene_stats"].shortest_scene_duration_sec for r in per_video_results if r["scene_stats"].shortest_scene_duration_sec is not None]
        all_maxs = [r["scene_stats"].longest_scene_duration_sec for r in per_video_results if r["scene_stats"].longest_scene_duration_sec is not None]
        cpm = round((total_cuts / total_dur) * 60.0, 2) if total_dur > 0 else 0.0

        scene_stats = SceneStatistics(
            cut_timestamps=per_video_results[0]["scene_stats"].cut_timestamps,
            total_cuts=total_cuts,
            total_scenes=total_scenes,
            average_scene_duration_sec=avg_dur,
            median_scene_duration_sec=round(sum(all_meds) / len(all_meds), 3) if all_meds else None,
            shortest_scene_duration_sec=min(all_mins) if all_mins else None,
            longest_scene_duration_sec=max(all_maxs) if all_maxs else None,
            cuts_per_minute=cpm,
            scene_detect_threshold=per_video_results[0]["scene_stats"].scene_detect_threshold,
        )
        pace = EditingPace(
            classification=classify_pace(avg_dur, thresholds),  # type: ignore[arg-type]
            cuts_per_minute=cpm,
            thresholds=thresholds,
            confidence=round(sum(r["editing_pace"].confidence for r in per_video_results) / len(per_video_results), 3),
            notes=f"Aggregated across {len(per_video_results)} reference videos ({total_dur:.2f}s total).",
        )

        # Merge palette colors by hex share
        pal_acc: dict[str, tuple[list[int], float]] = {}
        for r in per_video_results:
            for c in r["color_profile"].dominant_palette:
                prev = pal_acc.get(c.hex)
                if prev:
                    pal_acc[c.hex] = (prev[0], prev[1] + c.share)
                else:
                    pal_acc[c.hex] = (c.rgb, c.share)
        total_share = sum(v[1] for v in pal_acc.values()) or 1.0
        merged_pal = [
            PaletteColor(hex=hx, rgb=rgb, share=round(sh / total_share, 4))
            for hx, (rgb, sh) in sorted(pal_acc.items(), key=lambda item: item[1][1], reverse=True)[:5]
        ]
        warmth = _avg_opt([r["color_profile"].warmth_score for r in per_video_results]) or 0.0
        tendency = "warm" if warmth >= 0.05 else ("cool" if warmth <= -0.05 else "neutral")
        color_prof = ColorProfile(
            sampled_frame_count=sum(r["color_profile"].sampled_frame_count for r in per_video_results),
            dominant_palette=merged_pal,
            average_brightness=_avg_opt([r["color_profile"].average_brightness for r in per_video_results]),
            contrast_estimate=_avg_opt([r["color_profile"].contrast_estimate for r in per_video_results]),
            saturation_estimate=_avg_opt([r["color_profile"].saturation_estimate for r in per_video_results]),
            warm_cool_tendency=tendency,  # type: ignore[arg-type]
            warmth_score=max(-1.0, min(1.0, warmth)),
            shadow_ratio=_avg_opt([r["color_profile"].shadow_ratio for r in per_video_results]),
            highlight_ratio=_avg_opt([r["color_profile"].highlight_ratio for r in per_video_results]),
            shadow_mean_luma=_avg_opt([r["color_profile"].shadow_mean_luma for r in per_video_results]),
            highlight_mean_luma=_avg_opt([r["color_profile"].highlight_mean_luma for r in per_video_results]),
        )

        # Transitions summary
        abrupt = sum(r["transition_profile"].abrupt_cut_count for r in per_video_results)
        dissolves = sum(r["transition_profile"].dissolve_candidate_count for r in per_video_results)
        unknowns = sum(r["transition_profile"].unknown_count for r in per_video_results)
        all_cands = [c for r in per_video_results for c in r["transition_profile"].candidates][:30]
        dom_t = "hard_cut" if abrupt > 0 and abrupt >= dissolves else ("dissolve_candidate" if dissolves > 0 else "unknown")
        trans_prof = TransitionProfile(
            abrupt_cut_count=abrupt,
            fade_in_detected=any(r["transition_profile"].fade_in_detected for r in per_video_results),
            fade_out_detected=any(r["transition_profile"].fade_out_detected for r in per_video_results),
            dissolve_candidate_count=dissolves,
            unknown_count=unknowns,
            dominant_transition=dom_t,  # type: ignore[arg-type]
            candidates=all_cands,
            notes=f"Aggregated across {len(per_video_results)} reference videos.",
        )

        # Motion summary
        peaks = [r["motion_profile"].peak_motion_intensity for r in per_video_results if r["motion_profile"].peak_motion_intensity is not None]
        motion_prof = MotionProfile(
            sampled_pair_count=sum(r["motion_profile"].sampled_pair_count for r in per_video_results),
            average_motion_intensity=_avg_opt([r["motion_profile"].average_motion_intensity for r in per_video_results]),
            peak_motion_intensity=max(peaks) if peaks else None,
            static_section_ratio=_avg_opt([r["motion_profile"].static_section_ratio for r in per_video_results]),
            high_motion_section_ratio=_avg_opt([r["motion_profile"].high_motion_section_ratio for r in per_video_results]),
            segments=[s for r in per_video_results for s in r["motion_profile"].segments][:30],
            notes=f"Aggregated across {len(per_video_results)} reference videos.",
        )

        # Audio summary across videos with audio
        with_audio = [r["audio_profile"] for r in per_video_results if r["audio_profile"].has_audio]
        if not with_audio:
            audio_prof = AudioProfile(
                has_audio=False,
                bpm_note="None of the analysed reference videos contained an audio stream.",
                warnings=["No audio streams detected across reference assets."],
            )
        else:
            bpms = [a.estimated_bpm for a in with_audio if a.estimated_bpm is not None]
            bpm_confs = [a.bpm_confidence for a in with_audio if a.bpm_confidence is not None]
            audio_prof = AudioProfile(
                has_audio=True,
                audio_duration_sec=round(sum(a.audio_duration_sec or 0.0 for a in with_audio), 3),
                integrated_loudness_lufs=_avg_opt([a.integrated_loudness_lufs for a in with_audio]),
                loudness_range_lu=_avg_opt([a.loudness_range_lu for a in with_audio]),
                true_peak_dbfs=_avg_opt([a.true_peak_dbfs for a in with_audio]),
                rms_energy_mean=_avg_opt([a.rms_energy_mean for a in with_audio]),
                rms_energy_peak=_avg_opt([a.rms_energy_peak for a in with_audio]),
                silence_intervals=[s for a in with_audio for s in a.silence_intervals][:50],
                silence_ratio=_avg_opt([a.silence_ratio for a in with_audio]),
                estimated_bpm=round(sum(bpms) / len(bpms), 1) if bpms else None,
                bpm_confidence=round(sum(bpm_confs) / len(bpm_confs), 3) if bpm_confs else None,
                bpm_note="Averaged across references with reliable BPM." if bpms else "BPM could not be estimated reliably across reference videos.",
                warnings=[w for a in with_audio for w in a.warnings],
            )

        # Captions summary
        cap_ratio = _avg_opt([r["caption_profile"].text_presence_ratio for r in per_video_results]) or 0.0
        first_det = next((r["caption_profile"] for r in per_video_results if r["caption_profile"].text_presence_detected), None)
        cap_prof = first_det.model_copy(update={"text_presence_ratio": cap_ratio}) if first_det else per_video_results[0]["caption_profile"]

    conf_scores = ConfidenceScores(
        scene_detection=pace.confidence,
        color_analysis=0.82 if color_prof.sampled_frame_count >= 4 else (0.5 if color_prof.sampled_frame_count > 0 else 0.0),
        transition_analysis=0.6 if trans_prof.abrupt_cut_count > 0 else 0.35,
        motion_analysis=0.72 if motion_prof.sampled_pair_count >= 3 else (0.45 if motion_prof.sampled_pair_count > 0 else 0.0),
        audio_analysis=(0.8 if audio_prof.integrated_loudness_lufs is not None else 0.4) if audio_prof.has_audio else 0.0,
        caption_analysis=0.4 if cap_prof.text_presence_detected else 0.3,
    )
    active_confs = [
        conf_scores.scene_detection,
        conf_scores.color_analysis,
        conf_scores.transition_analysis,
        conf_scores.motion_analysis,
        conf_scores.caption_analysis,
    ]
    if audio_prof.has_audio:
        active_confs.append(conf_scores.audio_analysis)
    conf_scores.overall = round(sum(active_confs) / len(active_confs), 3)

    final_name = (profile_name or "").strip() or f"Reference Profile ({len(asset_ids)} video{'s' if len(asset_ids) != 1 else ''})"
    return ReferenceStyleProfile(
        profile_id=prof_id,
        project_id=pid,
        profile_name=final_name,
        source_asset_ids=asset_ids,
        video_metadata=metadata_list,
        scene_statistics=scene_stats,
        editing_pace=pace,
        colour_profile=color_prof,
        transition_profile=trans_prof,
        motion_profile=motion_prof,
        audio_profile=audio_prof,
        caption_profile=cap_prof,
        analysis_warnings=warnings,
        confidence_scores=conf_scores,
        created_at=now,
        updated_at=now,
        engine_version=ENGINE_VERSION,
    )


def save_profile(profile: ReferenceStyleProfile) -> ReferenceStyleProfile:
    """Persist profile JSON to `data/projects/{project_id}/profiles/{profile_id}.json` and SQLite."""
    pid = validate_uuid(profile.project_id, "project_id")
    prof_id = validate_uuid(profile.profile_id, "profile_id")
    profiles_dir = ensure_within(config.PROJECTS_ROOT, config.PROJECTS_ROOT / pid / "profiles")
    profiles_dir.mkdir(parents=True, exist_ok=True)
    dest = ensure_within(profiles_dir, profiles_dir / f"{prof_id}.json")
    rel_path = dest.relative_to(config.DATA_ROOT).as_posix()

    stored = profile.model_copy(update={"storage_path": rel_path})
    payload_str = json.dumps(stored.model_dump(), indent=2)
    dest.write_text(payload_str, encoding="utf-8")

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO reference_profiles (id, project_id, profile_name, source_asset_ids_json, storage_path, profile_json, engine_version, created_at, updated_at)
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


def load_profile(profile_id: str) -> ReferenceStyleProfile | None:
    prof_id = validate_uuid(profile_id, "profile_id")
    with get_conn() as conn:
        row = conn.execute("SELECT profile_json FROM reference_profiles WHERE id = ?", (prof_id,)).fetchone()
    if not row:
        return None
    return ReferenceStyleProfile.model_validate(json.loads(row["profile_json"]))


def list_profiles(project_id: str | None = None, limit: int = 50) -> list[ReferenceStyleProfile]:
    bounded = max(1, min(200, int(limit)))
    with get_conn() as conn:
        if project_id:
            pid = validate_uuid(project_id, "project_id")
            rows = conn.execute(
                "SELECT profile_json FROM reference_profiles WHERE project_id = ? ORDER BY updated_at DESC LIMIT ?",
                (pid, bounded),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT profile_json FROM reference_profiles ORDER BY updated_at DESC LIMIT ?",
                (bounded,),
            ).fetchall()
    return [ReferenceStyleProfile.model_validate(json.loads(r["profile_json"])) for r in rows]


def update_profile(profile_id: str, patch: ReferenceStyleProfilePatch) -> ReferenceStyleProfile | None:
    existing = load_profile(profile_id)
    if not existing:
        return None

    data = existing.model_dump()
    if patch.profile_name is not None:
        data["profile_name"] = patch.profile_name.strip()
    if patch.editing_pace is not None:
        data["editing_pace"] = {**data["editing_pace"], **patch.editing_pace}
    if patch.colour_profile is not None:
        data["colour_profile"] = {**data["colour_profile"], **patch.colour_profile}
    if patch.transition_profile is not None:
        data["transition_profile"] = {**data["transition_profile"], **patch.transition_profile}
    if patch.motion_profile is not None:
        data["motion_profile"] = {**data["motion_profile"], **patch.motion_profile}
    if patch.audio_profile is not None:
        data["audio_profile"] = {**data["audio_profile"], **patch.audio_profile}
    if patch.caption_profile is not None:
        data["caption_profile"] = {**data["caption_profile"], **patch.caption_profile}
    if patch.analysis_warnings is not None:
        data["analysis_warnings"] = list(patch.analysis_warnings)
    data["updated_at"] = utc_now()

    updated = ReferenceStyleProfile.model_validate(data)
    return save_profile(updated)

