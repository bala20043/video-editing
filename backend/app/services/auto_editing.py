"""Phase 4: AI-Powered Automatic Video Editing service.

Reuses Phase 2 footage analysis (style_editing.py) and Phase 3 multi-track
project format & FFmpeg export pipeline (multitrack_editor.py).

Every AI-generated edit is saved as a genuine editable Multi-Track Studio
project under workspace/projects/<project_id>/project.json.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

import httpx

from app.services import multitrack_editor as mt
from app.services import style_editing as se

VIDEO_EXTS = mt.VIDEO_EXTS
AUDIO_EXTS = mt.AUDIO_EXTS


def detect_transcription_backend() -> str | None:
    for mod in ("faster_whisper", "whisper"):
        if importlib.util.find_spec(mod) is not None:
            return mod
    return None


def detect_ai_planner() -> str | None:
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        return "gemini"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai"
    return None


def get_options() -> dict[str, Any]:
    provider = detect_ai_planner()
    transcriber = detect_transcription_backend()
    return {
        "ai_planner_provider": provider,
        "ai_planner_configured": provider is not None,
        "planner_mode": provider if provider else "deterministic-fallback",
        "transcription_available": transcriber is not None,
        "transcription_backend": transcriber,
        "allowed_video_extensions": sorted(VIDEO_EXTS),
        "allowed_audio_extensions": sorted(AUDIO_EXTS),
        "aspect_ratios": list(mt.ASPECT_DIMS.keys()),
        "resolutions": list(mt.RES_SCALE.keys()),
        "max_asset_bytes": mt.MAX_ASSET_BYTES,
    }


def _detect_black_intervals(
    path: Path, min_dur: float = 0.25, source_start: float = 0.0, duration: float | None = None
) -> list[tuple[float, float]]:
    """Detect dark/black segments using FFmpeg blackdetect filter."""
    proc = subprocess.run(
        [
            "ffmpeg", "-v", "info",
            *( ["-ss", f"{source_start:.3f}"] if source_start > 0 else [] ),
            "-i", str(path),
            *( ["-t", f"{duration:.3f}"] if duration is not None else [] ),
            "-vf", f"blackdetect=d={min_dur:.2f}:pix_th=0.10",
            "-an", "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
    )
    pat = re.compile(r"black_start:([\d.]+)\s+black_end:([\d.]+)")
    intervals: list[tuple[float, float]] = []
    for line in (proc.stderr or "").splitlines():
        m = pat.search(line)
        if m:
            intervals.append((round(float(m.group(1)) + source_start, 2), round(float(m.group(2)) + source_start, 2)))
    return intervals


def _detect_silence_intervals(
    path: Path, has_audio: bool, noise_db: str = "-32dB", min_dur: float = 0.45,
    source_start: float = 0.0, duration: float | None = None,
) -> list[tuple[float, float]]:
    """Detect silent audio segments using FFmpeg silencedetect filter."""
    if not has_audio:
        return []
    proc = subprocess.run(
        [
            "ffmpeg", "-v", "info",
            *( ["-ss", f"{source_start:.3f}"] if source_start > 0 else [] ),
            "-i", str(path),
            *( ["-t", f"{duration:.3f}"] if duration is not None else [] ),
            "-vn",
            "-af", f"silencedetect=noise={noise_db}:d={min_dur:.2f}",
            "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
    )
    out: list[tuple[float, float]] = []
    cur_start: float | None = None
    for line in (proc.stderr or "").splitlines():
        ms = re.search(r"silence_start:\s*([\d.]+)", line)
        if ms:
            cur_start = float(ms.group(1))
        me = re.search(r"silence_end:\s*([\d.]+)", line)
        if me and cur_start is not None:
            out.append((round(cur_start + source_start, 2), round(float(me.group(1)) + source_start, 2)))
            cur_start = None
    return out


def _overlap_seconds(a0: float, a1: float, intervals: list[tuple[float, float]]) -> float:
    total = 0.0
    for b0, b1 in intervals:
        total += max(0.0, min(a1, b1) - max(a0, b0))
    return total


def _parse_instruction(instruction: str, target_duration: float) -> dict[str, Any]:
    """Derive editing plan parameters from instruction using optional LLM or deterministic fallback."""
    text = (instruction or "").strip()
    lower = text.lower()

    # Reliable non-API deterministic defaults
    pacing = "balanced"
    shot_dur = 2.8
    transition = "fade-in-out"
    trans_dur = 0.3
    title = ""

    if any(k in lower for k in ("fast", "reel", "energetic", "punchy", "quick", "hype", "tiktok", "short")):
        pacing = "fast"
        shot_dur = 1.8
        transition = "fade-in"
        trans_dur = 0.2
    elif any(k in lower for k in ("calm", "slow", "cinematic", "documentary", "story", "smooth")):
        pacing = "slow"
        shot_dur = 3.8
        transition = "fade-in-out"
        trans_dur = 0.45

    if "hard cut" in lower or "no fade" in lower or "no transition" in lower:
        transition = "none"
        trans_dur = 0.0

    # Derive a short clean opening title from instruction
    if text:
        words = re.sub(r"[^\w\s-]", "", text).split()
        title = " ".join(words[:5]).strip().title()[:48]
    if not title:
        title = "FrameLab Auto Edit"

    mode = "deterministic-fallback"
    provider = detect_ai_planner()
    if provider and text:
        try:
            prompt = (
                "Return ONLY JSON with keys pacing ('fast'|'balanced'|'slow'), shot_duration (number 1.2-5.0), "
                "transition ('none'|'fade-in'|'fade-out'|'fade-in-out'), title (max 5 words). "
                f"User instruction: {text}. Target duration: {target_duration}s."
            )
            raw_json = ""
            if provider == "gemini":
                key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
                model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                with httpx.Client(timeout=20.0) as client:
                    r = client.post(url, params={"key": key}, json={"contents": [{"parts": [{"text": prompt}]}]})
                if r.status_code < 400:
                    cands = r.json().get("candidates") or []
                    parts = (((cands[0].get("content") or {}).get("parts")) or []) if cands else []
                    raw_json = "".join(p.get("text", "") for p in parts)
            else:
                key = os.environ.get("OPENAI_API_KEY")
                model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
                with httpx.Client(timeout=20.0) as client:
                    r = client.post(
                        "https://api.openai.com/v1/chat/completions",
                        headers={"Authorization": f"Bearer {key}"},
                        json={"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 120},
                    )
                if r.status_code < 400:
                    choices = r.json().get("choices") or []
                    raw_json = ((choices[0].get("message") or {}).get("content", "") if choices else "")

            m = re.search(r"\{[\s\S]*\}", raw_json)
            if m:
                parsed = json.loads(m.group(0))
                if parsed.get("pacing") in {"fast", "balanced", "slow"}:
                    pacing = parsed["pacing"]
                if isinstance(parsed.get("shot_duration"), (int, float)):
                    shot_dur = max(1.2, min(5.0, float(parsed["shot_duration"])))
                if parsed.get("transition") in {"none", "fade-in", "fade-out", "fade-in-out"}:
                    transition = parsed["transition"]
                if parsed.get("title"):
                    title = str(parsed["title"]).strip()[:48]
                mode = provider
        except Exception:
            # Gracefully stay on deterministic fallback if external API fails
            mode = "deterministic-fallback"

    return {
        "mode": mode,
        "pacing": pacing,
        "shot_duration": round(shot_dur, 2),
        "transition": transition,
        "transition_duration": round(trans_dur, 2),
        "title": title,
    }


def _analyse_and_rank_clips(
    project: dict[str, Any],
    video_assets: list[dict[str, Any]],
    shot_dur: float,
    source_range: tuple[float, float] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Analyse each raw video for scenes, black frames, silence, and motion/detail quality."""
    assets_dir = mt._safe_project_dir(project["project_id"]) / "assets"
    report: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []

    for asset in video_assets:
        src = (assets_dir / asset["filename"]).resolve()
        full_dur = max(0.5, float(asset["duration"]))
        analysis_start = source_range[0] if source_range else 0.0
        analysis_end = min(source_range[1], full_dur) if source_range else full_dur
        dur = max(0.5, analysis_end - analysis_start)
        cuts = se._detect_scene_cuts(src, source_start=analysis_start, duration=dur)
        blacks = _detect_black_intervals(src, source_start=analysis_start, duration=dur)
        silences = _detect_silence_intervals(
            src, bool(asset.get("has_audio")), source_start=analysis_start, duration=dur
        )
        windows = se._score_video_windows(src, dur, min(dur, shot_dur), source_start=analysis_start)

        scored_windows: list[dict[str, Any]] = []
        for w in windows:
            w_dur = max(0.2, w["end"] - w["start"])
            black_ratio = _overlap_seconds(w["start"], w["end"], blacks) / w_dur
            silence_ratio = _overlap_seconds(w["start"], w["end"], silences) / w_dur if asset.get("has_audio") else 0.0
            adj_score = float(w["score"])
            reasons: list[str] = []

            if black_ratio >= 0.45:
                adj_score -= 0.45
                reasons.append("mostly black frame (removed)")
            elif black_ratio > 0.1:
                adj_score -= 0.15
                reasons.append("partial dark frames")

            if asset.get("has_audio"):
                if silence_ratio >= 0.7:
                    adj_score -= 0.18
                    reasons.append("mostly silent")
                elif silence_ratio <= 0.35:
                    adj_score += 0.10
                    reasons.append("active speech/audio")

            if not reasons:
                reasons.append(w.get("reason", "good visual quality"))

            adj_score = round(max(0.0, min(1.0, adj_score)), 3)
            entry = {
                "asset_id": asset["id"],
                "original_name": asset["original_name"],
                "start": w["start"],
                "end": w["end"],
                "duration": round(w_dur, 2),
                "score": adj_score,
                "black_ratio": round(black_ratio, 2),
                "silence_ratio": round(silence_ratio, 2),
                "has_speech_like_audio": bool(asset.get("has_audio") and silence_ratio < 0.65),
                "reason": "; ".join(reasons),
                "dropped": black_ratio >= 0.65,
            }
            scored_windows.append(entry)
            if not entry["dropped"]:
                candidates.append(entry)

        report.append({
            "asset_id": asset["id"],
            "original_name": asset["original_name"],
            "duration": dur,
            "source_start": analysis_start,
            "source_end": analysis_end,
            "scene_cuts": len(cuts),
            "black_intervals": blacks,
            "silence_intervals": silences,
            "speech_detected_heuristic": bool(
                asset.get("has_audio") and (_overlap_seconds(0.0, dur, silences) / dur) < 0.65
            ),
            "candidate_windows": len(scored_windows),
            "dropped_black_windows": sum(1 for x in scored_windows if x["dropped"]),
        })

    candidates.sort(key=lambda c: c["score"], reverse=True)
    return report, candidates


def create_auto_edit(
    *,
    instruction: str,
    edit_mode: str = "full",
    target_duration: float | None = None,
    source_start: float | None = None,
    source_end: float | None = None,
    aspect_ratio: str,
    resolution: str,
    include_title: bool,
    video_uploads: list[tuple[Path, str]],
    music_upload: tuple[Path, str] | None = None,
) -> dict[str, Any]:
    """Create a Phase 3 Multi-Track project automatically and queue its FFmpeg export."""
    if not video_uploads:
        raise ValueError("Upload at least 1 raw video file.")
    if aspect_ratio not in mt.ASPECT_DIMS:
        raise ValueError(f"Unsupported aspect ratio: {aspect_ratio}")
    if resolution not in mt.RES_SCALE:
        raise ValueError(f"Unsupported resolution: {resolution}")
    if edit_mode not in {"full", "duration", "range"}:
        raise ValueError("Editing mode must be full, duration, or range.")
    if edit_mode == "duration":
        if target_duration is None or not 3 <= float(target_duration) <= 600:
            raise ValueError("Selected-duration mode requires a target between 3 and 600 seconds.")
        target_duration = float(target_duration)
    elif edit_mode == "range":
        if (
            source_start is None or source_end is None
            or not 0 <= float(source_start) < float(source_end)
            or float(source_end) - float(source_start) < 0.5
        ):
            raise ValueError("Source-range mode requires a valid range of at least 0.5 seconds.")
    else:
        target_duration = None

    plan_cfg = _parse_instruction(instruction, target_duration or 60.0)
    project = mt.create_project(
        name=f"AI Edit: {plan_cfg['title']}",
        aspect_ratio=aspect_ratio,
        resolution=resolution,
    )
    pid = project["project_id"]
    pdir = mt._safe_project_dir(pid)
    assets_dir = pdir / "assets"

    try:
        # Move validated temp uploads into the project's assets/ folder and register them
        video_assets: list[dict[str, Any]] = []
        for tmp_path, orig_name in video_uploads:
            ext = tmp_path.suffix.lower()
            dest = assets_dir / f"media-{uuid.uuid4().hex[:8]}{ext}"
            shutil.move(str(tmp_path), str(dest))
            asset = mt.register_asset(pid, dest, orig_name, dest.stat().st_size)
            video_assets.append(asset)

        music_asset: dict[str, Any] | None = None
        if music_upload:
            m_path, m_name = music_upload
            ext = m_path.suffix.lower()
            dest = assets_dir / f"music-{uuid.uuid4().hex[:8]}{ext}"
            shutil.move(str(m_path), str(dest))
            music_asset = mt.register_asset(pid, dest, m_name, dest.stat().st_size)

        if edit_mode == "range":
            for asset in video_assets:
                if float(source_end) > float(asset["duration"]):
                    raise ValueError(
                        f"Source range end ({source_end:g}s) exceeds '{asset['original_name']}' duration ({asset['duration']:g}s)."
                    )

        # Analyse footage sequentially; range mode seeks and scans only the selected span.
        analysis_range = (float(source_start), float(source_end)) if edit_mode == "range" else None
        analysis_report, ranked = _analyse_and_rank_clips(
            project, video_assets, plan_cfg["shot_duration"], source_range=analysis_range
        )

        # Full and range modes preserve all usable source material. Only sustained
        # black intervals (>= 1s) are removed; silence is analysed but retained.
        if edit_mode in {"full", "range"}:
            selected = []
            for asset, report in zip(video_assets, analysis_report):
                lo = float(source_start) if edit_mode == "range" else 0.0
                hi = float(source_end) if edit_mode == "range" else float(asset["duration"])
                cursor_src = lo
                excluded = [(a, b) for a, b in report["black_intervals"] if b - a >= 1.0 and b > lo and a < hi]
                for black_start, black_end in excluded + [(hi, hi)]:
                    clean_end = min(hi, black_start)
                    # Multi-Track clips have a 0.2s minimum. Retain shorter valid
                    # non-black spans down to that supported floor.
                    if clean_end - cursor_src >= 0.2:
                        selected.append({
                            "asset_id": asset["id"], "original_name": asset["original_name"],
                            "start": round(cursor_src, 2), "end": round(clean_end, 2),
                            "duration": round(clean_end - cursor_src, 2), "score": 1.0,
                            "has_speech_like_audio": bool(asset.get("has_audio")),
                            "reason": "Source segment retained; sustained black frames removed" if excluded else "Full source segment retained",
                        })
                    cursor_src = max(cursor_src, min(hi, black_end))
        else:
            selected = []

        # Fallback if every window was filtered as black (never leave an empty edit)
        if edit_mode == "duration" and not ranked:
            first_v = video_assets[0]
            ranked = [{
                "asset_id": first_v["id"],
                "original_name": first_v["original_name"],
                "start": 0.0,
                "end": round(min(target_duration, first_v["duration"]), 2),
                "duration": round(min(target_duration, first_v["duration"]), 2),
                "score": 0.3,
                "has_speech_like_audio": bool(first_v.get("has_audio")),
                "reason": "Fallback window (footage appeared mostly dark)",
            }]

        # Greedily fill target_duration using top-ranked non-overlapping windows
        if edit_mode == "duration":
            accum = 0.0
            for cand in ranked:
                if accum >= target_duration - 0.3:
                    break
                overlaps = any(
                    s["asset_id"] == cand["asset_id"]
                    and not (cand["end"] <= s["start"] + 0.15 or cand["start"] >= s["end"] - 0.15)
                    for s in selected
                )
                if overlaps:
                    continue
                remaining = target_duration - accum
                seg_len = round(min(cand["duration"], max(0.8, remaining)), 2)
                picked = dict(cand)
                picked["end"] = round(picked["start"] + seg_len, 2)
                picked["duration"] = seg_len
                selected.append(picked)
                accum += seg_len

        # Arrange clips into genuine Phase 3 Multi-Track clips
        clips: list[dict[str, Any]] = []
        cursor = 0.0
        any_speech = any(s.get("has_speech_like_audio") for s in selected)
        for idx, s in enumerate(selected, start=1):
            clips.append({
                "id": f"auto-v-{idx:02d}",
                "asset_id": s["asset_id"],
                "label": s["original_name"],
                "kind": "video",
                "track": "V1",
                "timeline_start": round(cursor, 2),
                "duration": s["duration"],
                "source_start": s["start"],
                "source_end": s["end"],
                "volume": 1.0,
                "fade_in": 0.15 if idx == 1 else 0.0,
                "fade_out": 0.25 if idx == len(selected) else 0.0,
                "transition": plan_cfg["transition"],
                "transition_duration": plan_cfg["transition_duration"],
            })
            cursor += s["duration"]

        total_timeline_dur = round(max(1.0, cursor), 2)

        # Add user-supplied background music on A2 with ducking under speech & smooth fades
        if music_asset:
            mus_dur = round(min(total_timeline_dur, float(music_asset["duration"])), 2)
            clips.append({
                "id": "auto-a-music",
                "asset_id": music_asset["id"],
                "label": music_asset["original_name"],
                "kind": "audio",
                "track": "A2",
                "timeline_start": 0.0,
                "duration": max(0.5, mus_dur),
                "source_start": 0.0,
                "source_end": max(0.5, mus_dur),
                "volume": 0.30 if any_speech else 0.65,
                "fade_in": 0.4,
                "fade_out": 0.8,
            })

        # Add opening title overlay on T2 when enabled
        if include_title and plan_cfg["title"]:
            title_dur = round(min(2.8, total_timeline_dur), 2)
            clips.append({
                "id": "auto-t-title",
                "asset_id": None,
                "label": "Opening Title",
                "kind": "text",
                "track": "T2",
                "timeline_start": 0.2,
                "duration": max(0.8, title_dur - 0.2),
                "text": plan_cfg["title"],
                "font_size": 46 if aspect_ratio == "16:9" else 38,
                "color": "#ffffff",
            })

        # Honest subtitle status (no fake transcription; automatic Whisper execution deferred to keep RAM low)
        transcriber = detect_transcription_backend()
        subtitles_note = (
            f"'{transcriber}' is installed, but automatic Whisper model loading is deferred on low-RAM hardware; add captions manually in Multi-Track Studio (T1)."
            if transcriber
            else "No local speech transcription tool (whisper/faster-whisper) installed; add captions manually in Multi-Track Studio (T1)."
        )

        # Persist editable multi-track project & queue real FFmpeg export
        # Preserve the pre-apply empty timeline so the generated edit can be
        # undone/redone from the Auto Edit preview as well as Multi-Track Studio.
        mt.update_project(pid, {"clips": clips, "undo_stack": [[]]})
        export_state = mt.queue_project_export(pid)

        meta = {
            "project_id": pid,
            "instruction": instruction,
            "planner": plan_cfg,
            "edit_mode": edit_mode,
            "target_duration": target_duration,
            "requested_duration": target_duration,
            "source_range": {"start": source_start, "end": source_end} if edit_mode == "range" else None,
            "original_duration": round(sum(float(a["duration"]) for a in video_assets), 2),
            "actual_duration": total_timeline_dur,
            "selected_clips": selected,
            "analysis": analysis_report,
            "music_added": music_asset is not None,
            "music_ducked_for_speech": bool(music_asset and any_speech),
            "subtitles_generated": False,
            "subtitles_note": subtitles_note,
            "export": export_state,
        }
        (pdir / "auto_edit.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        return meta
    except Exception:
        mt.delete_project(pid)
        raise


def get_auto_edit_status(project_id: str) -> dict[str, Any] | None:
    pdir = mt._safe_project_dir(project_id)
    meta_file = pdir / "auto_edit.json"
    if not meta_file.exists():
        return None
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    meta["export"] = mt.get_export_status(project_id)
    return meta

