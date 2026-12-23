"""Reference-Based AI Video Editing service (Phase 2).

Uses lightweight local processing (FFmpeg, ffprobe, NumPy, Pillow, librosa)
and sequential execution so it runs comfortably on modest hardware without
large local AI models.

All data lives inside:
    workspace/style-editing/
        profiles/<profile_id>/profile.json + previews/*.jpg
        edits/<edit_id>/raw/* + job.json + out/export.mp4

Does NOT touch video_creation.py, workspace/motion-educator/examples/, or kit/.
"""

from __future__ import annotations

import json
import queue
import re
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.data_paths import data_root

import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[3]
STYLE_ROOT = data_root(REPO_ROOT) / "style-editing"
PROFILES_ROOT = STYLE_ROOT / "profiles"
EDITS_ROOT = STYLE_ROOT / "edits"

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{4,48}$")
PREVIEW_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,64}\.jpg$")

ALLOWED_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm"}
ALLOWED_TRANSITIONS = {"hard-cut", "clean-cut", "dissolve", "fade-black", "wipe-left"}
XFADE_MAP = {
    "dissolve": "fade",
    "fade-black": "fadeblack",
    "wipe-left": "wipeleft",
}
MAX_REF_FILES = 5
MAX_RAW_FILES = 12
MAX_FILE_BYTES = 150 * 1024 * 1024       # 150 MB per file
MAX_TOTAL_BYTES = 300 * 1024 * 1024      # 300 MB total per request

ASPECT_DIMENSIONS: dict[str, tuple[int, int]] = {
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
    "1:1": (1080, 1080),
}
RESOLUTION_SCALES: dict[str, float] = {
    "720p": 720 / 1080,
    "1080p": 1.0,
}

_lock = threading.Lock()
_edit_jobs: dict[str, dict[str, Any]] = {}
_edit_queue: queue.Queue[str] = queue.Queue()
_worker_lock = threading.Lock()
_worker_started = False


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_id(prefix: str) -> str:
    return f"{prefix}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"


def _safe_dir(root: Path, item_id: str) -> Path:
    if not ID_RE.match(item_id):
        raise ValueError("Invalid identifier.")
    root.mkdir(parents=True, exist_ok=True)
    target = (root / item_id).resolve()
    if root.resolve() not in target.parents:
        raise ValueError("Path escapes allowed directory.")
    return target


def _ensure_worker() -> None:
    global _worker_started
    with _worker_lock:
        if _worker_started:
            return
        t = threading.Thread(target=_edit_worker, daemon=True, name="framelab-style-edit-worker")
        t.start()
        _worker_started = True


def _edit_worker() -> None:
    while True:
        edit_id = _edit_queue.get()
        try:
            _run_edit_render(edit_id)
        finally:
            _edit_queue.task_done()


def probe_video(path: Path) -> dict[str, Any]:
    """Probe media metadata using ffprobe."""
    try:
        out = subprocess.check_output(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration,size",
                "-show_entries", "stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels",
                "-of", "json",
                str(path),
            ],
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"Could not read video file '{path.name}'.") from exc

    data = json.loads(out)
    streams = data.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not v_stream:
        raise ValueError(f"File '{path.name}' contains no video stream.")
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    fps_raw = v_stream.get("r_frame_rate", "30/1")
    try:
        num, den = fps_raw.split("/")
        fps = round(float(num) / max(1.0, float(den)), 2)
    except Exception:
        fps = 30.0

    dur = float(data.get("format", {}).get("duration", 0.0) or 0.0)
    return {
        "duration": round(dur, 3),
        "size_bytes": int(data.get("format", {}).get("size", path.stat().st_size)),
        "width": int(v_stream.get("width", 0)),
        "height": int(v_stream.get("height", 0)),
        "fps": fps,
        "video_codec": v_stream.get("codec_name", "unknown"),
        "has_audio": a_stream is not None,
        "audio_codec": a_stream.get("codec_name") if a_stream else None,
    }


def _detect_scene_cuts(path: Path, threshold: float = 0.28, source_start: float = 0.0, duration: float | None = None) -> list[float]:
    """Detect real shot boundaries using FFmpeg scene-change filter."""
    cmd = ["ffmpeg", "-v", "info"]
    if source_start > 0:
        cmd += ["-ss", f"{source_start:.3f}"]
    cmd += [
        "-i", str(path),
    ]
    if duration is not None:
        cmd += ["-t", f"{duration:.3f}"]
    cmd += [
        "-vf", f"select='gt(scene,{threshold})',showinfo",
        "-an", "-f", "null", "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    pts_pat = re.compile(r"pts_time:([\d.]+)")
    cuts: list[float] = []
    for line in (proc.stderr or "").splitlines():
        if "showinfo" not in line:
            continue
        m = pts_pat.search(line)
        if m:
            t = round(float(m.group(1)) + source_start, 3)
            if not cuts or t - cuts[-1] >= 0.25:
                cuts.append(t)
    return cuts


def _extract_preview_frames(path: Path, previews_dir: Path, prefix: str, duration: float, count: int = 3) -> list[str]:
    """Extract representative JPEG preview frames for visual inspection."""
    previews_dir.mkdir(parents=True, exist_ok=True)
    if duration <= 0.4:
        fractions = [0.0]
    elif count == 1:
        fractions = [0.3]
    else:
        fractions = [0.15, 0.5, 0.82][:count]

    saved: list[str] = []
    for i, frac in enumerate(fractions, start=1):
        ts = max(0.0, min(max(0.0, duration - 0.1), duration * frac))
        fname = f"{prefix}-{i}.jpg"
        dest = previews_dir / fname
        proc = subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-ss", f"{ts:.3f}",
                "-i", str(path),
                "-vf", "scale=480:-2",
                "-frames:v", "1",
                "-q:v", "4",
                str(dest),
            ],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0 and dest.exists() and dest.stat().st_size > 0:
            saved.append(fname)
    return saved


def _analyse_frames_color_and_motion(path: Path, duration: float) -> dict[str, Any]:
    """Analyse sampled frames for brightness, contrast, saturation, warmth, palette, and motion."""
    with _tmp_frames_dir(path.parent) as tmp:
        fps_sample = min(1.5, max(0.4, 16.0 / max(1.0, duration)))
        proc = subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-i", str(path),
                "-vf", f"fps={fps_sample:.3f},scale=160:-2",
                "-frames:v", "20",
                str(tmp / "f_%03d.png"),
            ],
            capture_output=True,
            text=True,
        )
        frame_paths = sorted(tmp.glob("f_*.png"))
        if proc.returncode != 0 or not frame_paths:
            return {
                "brightness": 0.5,
                "contrast": 1.0,
                "saturation": 1.0,
                "warmth": "neutral",
                "palette": ["#2b302c", "#59635a", "#b5f36d"],
                "motion_energy": 0.0,
                "motion_level": "static",
            }

        arrays: list[np.ndarray] = []
        hsv_sats: list[float] = []
        for fp in frame_paths:
            with Image.open(fp) as im:
                rgb = np.asarray(im.convert("RGB"), dtype=np.float32) / 255.0
                arrays.append(rgb)
                hsv = np.asarray(im.convert("HSV"), dtype=np.float32) / 255.0
                hsv_sats.append(float(hsv[:, :, 1].mean()))

        lumas = [float((0.299 * a[:, :, 0] + 0.587 * a[:, :, 1] + 0.114 * a[:, :, 2]).mean()) for a in arrays]
        stds = [float((0.299 * a[:, :, 0] + 0.587 * a[:, :, 1] + 0.114 * a[:, :, 2]).std()) for a in arrays]
        brightness = float(np.mean(lumas))
        contrast = float(np.clip(np.mean(stds) * 4.0, 0.7, 1.5))
        saturation = float(np.clip(np.mean(hsv_sats) * 2.2, 0.6, 1.6))

        mean_r = float(np.mean([a[:, :, 0].mean() for a in arrays]))
        mean_b = float(np.mean([a[:, :, 2].mean() for a in arrays]))
        diff_rb = mean_r - mean_b
        warmth = "warm" if diff_rb > 0.04 else ("cool" if diff_rb < -0.04 else "neutral")

        # Dominant palette via Pillow median-cut quantization on the middle frame
        mid_fp = frame_paths[len(frame_paths) // 2]
        with Image.open(mid_fp) as mid_im:
            quant = mid_im.convert("RGB").resize((96, 54)).quantize(colors=4, method=Image.Quantize.MEDIANCUT)
            pal = quant.getpalette() or []
            counts = sorted(quant.getcolors() or [], reverse=True)
            palette: list[str] = []
            for _, color_idx in counts[:4]:
                base = color_idx * 3
                if base + 2 < len(pal):
                    palette.append(f"#{pal[base]:02x}{pal[base + 1]:02x}{pal[base + 2]:02x}")
            if not palette:
                palette = ["#2b302c", "#59635a", "#b5f36d"]

        # Motion energy from mean absolute frame-to-frame luminance difference
        motion_diffs: list[float] = []
        for i in range(1, len(arrays)):
            g1 = 0.299 * arrays[i - 1][:, :, 0] + 0.587 * arrays[i - 1][:, :, 1] + 0.114 * arrays[i - 1][:, :, 2]
            g2 = 0.299 * arrays[i][:, :, 0] + 0.587 * arrays[i][:, :, 1] + 0.114 * arrays[i][:, :, 2]
            motion_diffs.append(float(np.abs(g2 - g1).mean()))
        motion_energy = round(float(np.mean(motion_diffs)) if motion_diffs else 0.0, 4)
        motion_level = "dynamic" if motion_energy >= 0.08 else ("moderate" if motion_energy >= 0.03 else "calm")

        return {
            "brightness": round(brightness, 3),
            "contrast": round(contrast, 3),
            "saturation": round(saturation, 3),
            "warmth": warmth,
            "palette": palette,
            "motion_energy": motion_energy,
            "motion_level": motion_level,
        }


class _tmp_frames_dir:
    def __init__(self, parent: Path) -> None:
        self.path = parent / f".tmp-{uuid.uuid4().hex[:8]}"

    def __enter__(self) -> Path:
        self.path.mkdir(parents=True, exist_ok=True)
        return self.path

    def __exit__(self, *_: Any) -> None:
        shutil.rmtree(self.path, ignore_errors=True)


def _analyse_audio(path: Path, has_audio: bool, duration: float) -> dict[str, Any]:
    """Measure audio loudness (dB) and estimate tempo (BPM) via librosa when present."""
    if not has_audio:
        return {"has_audio": False, "mean_volume_db": None, "bpm": None, "energy": "silent"}

    mean_db = None
    vol_proc = subprocess.run(
        ["ffmpeg", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    m = re.search(r"mean_volume:\s*(-?[\d.]+)\s*dB", vol_proc.stderr or "")
    if m:
        mean_db = float(m.group(1))

    bpm = None
    try:
        import librosa

        wav_tmp = path.parent / f".tmp-audio-{uuid.uuid4().hex[:8]}.wav"
        try:
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-i", str(path),
                    "-t", f"{min(30.0, max(2.0, duration)):.2f}",
                    "-ac", "1", "-ar", "22050",
                    str(wav_tmp),
                ],
                check=True,
                capture_output=True,
            )
            y, sr = librosa.load(str(wav_tmp), sr=22050, mono=True)
            if y.size > sr:
                tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
                val = float(np.atleast_1d(tempo)[0])
                if 40.0 <= val <= 220.0:
                    bpm = round(val, 1)
        finally:
            wav_tmp.unlink(missing_ok=True)
    except Exception:
        bpm = None

    energy = "high" if (mean_db is not None and mean_db > -18) else ("medium" if (mean_db is not None and mean_db > -30) else "quiet")
    return {
        "has_audio": True,
        "mean_volume_db": mean_db,
        "bpm": bpm,
        "energy": energy,
    }


def _classify_pacing(avg_shot: float) -> str:
    if avg_shot <= 2.2:
        return "fast"
    if avg_shot <= 4.5:
        return "balanced"
    return "slow"


def _compute_aspect_label(w: int, h: int) -> str:
    if h > w:
        return "9:16"
    if abs(w - h) <= max(w, h) * 0.1:
        return "1:1"
    return "16:9"


def analyse_references(
    ref_files: list[tuple[Path, str]],
    *,
    profile_name: str = "",
) -> dict[str, Any]:
    """Sequentially analyse 1–5 reference videos and save an editable Style Profile."""
    if not ref_files:
        raise ValueError("Upload at least 1 reference video.")
    if len(ref_files) > MAX_REF_FILES:
        raise ValueError(f"A maximum of {MAX_REF_FILES} reference videos is allowed.")

    profile_id = _make_id("style")
    profile_dir = _safe_dir(PROFILES_ROOT, profile_id)
    previews_dir = profile_dir / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)

    summaries: list[dict[str, Any]] = []
    all_shot_durs: list[float] = []
    all_cuts_per_min: list[float] = []
    all_brightness: list[float] = []
    all_contrast: list[float] = []
    all_saturation: list[float] = []
    all_motion: list[float] = []
    all_bpms: list[float] = []
    all_lufs: list[float] = []
    all_palette: list[str] = []
    aspect_votes: list[str] = []
    warmth_votes: list[str] = []

    for idx, (ref_path, orig_name) in enumerate(ref_files, start=1):
        meta = probe_video(ref_path)
        dur = max(0.5, meta["duration"])
        cuts = _detect_scene_cuts(ref_path)
        boundaries = [0.0, *cuts, dur]
        shot_durs = [round(boundaries[i + 1] - boundaries[i], 2) for i in range(len(boundaries) - 1) if boundaries[i + 1] - boundaries[i] > 0.15]
        if not shot_durs:
            shot_durs = [round(dur, 2)]
        avg_shot = round(float(np.mean(shot_durs)), 2)
        cuts_per_min = round((len(cuts) / max(0.1, dur)) * 60.0, 1)

        color_motion = _analyse_frames_color_and_motion(ref_path, dur)
        audio_info = _analyse_audio(ref_path, meta["has_audio"], dur)
        preview_files = _extract_preview_frames(ref_path, previews_dir, f"ref{idx}", dur, count=3)

        all_shot_durs.append(avg_shot)
        all_cuts_per_min.append(cuts_per_min)
        all_brightness.append(color_motion["brightness"])
        all_contrast.append(color_motion["contrast"])
        all_saturation.append(color_motion["saturation"])
        all_motion.append(color_motion["motion_energy"])
        warmth_votes.append(color_motion["warmth"])
        aspect_votes.append(_compute_aspect_label(meta["width"], meta["height"]))
        for c in color_motion["palette"]:
            if c not in all_palette:
                all_palette.append(c)
        if audio_info["bpm"] is not None:
            all_bpms.append(audio_info["bpm"])
        if audio_info["mean_volume_db"] is not None:
            all_lufs.append(audio_info["mean_volume_db"])

        summaries.append({
            "index": idx,
            "filename": orig_name,
            "duration": meta["duration"],
            "width": meta["width"],
            "height": meta["height"],
            "fps": meta["fps"],
            "cut_count": len(cuts),
            "avg_shot_duration": avg_shot,
            "cuts_per_min": cuts_per_min,
            "motion_level": color_motion["motion_level"],
            "motion_energy": color_motion["motion_energy"],
            "warmth": color_motion["warmth"],
            "palette": color_motion["palette"],
            "audio": audio_info,
            "previews": [f"/api/style/profiles/{profile_id}/previews/{f}" for f in preview_files],
        })

    avg_shot_all = round(float(np.mean(all_shot_durs)), 2)
    avg_cpm = round(float(np.mean(all_cuts_per_min)), 1)
    avg_bright = float(np.mean(all_brightness))
    avg_contrast = float(np.mean(all_contrast))
    avg_sat = float(np.mean(all_saturation))
    avg_motion = float(np.mean(all_motion))
    preferred_aspect = max(set(aspect_votes), key=aspect_votes.count)
    preferred_warmth = max(set(warmth_votes), key=warmth_votes.count)

    # Convert measured brightness into a subtle FFmpeg eq offset (-0.15..+0.15)
    eq_brightness = round(float(np.clip((avg_bright - 0.5) * 0.35, -0.15, 0.15)), 3)
    eq_contrast = round(float(np.clip(avg_contrast, 0.85, 1.35)), 3)
    eq_saturation = round(float(np.clip(avg_sat, 0.75, 1.4)), 3)

    pacing = _classify_pacing(avg_shot_all)
    name = (profile_name or "").strip() or f"{pacing.title()} {preferred_aspect} Style ({len(ref_files)} ref{'s' if len(ref_files) != 1 else ''})"

    profile: dict[str, Any] = {
        "profile_id": profile_id,
        "name": name,
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "reference_count": len(ref_files),
        "aspect_ratio": preferred_aspect,
        "pacing": {
            "label": pacing,
            "target_shot_duration": max(1.0, min(8.0, avg_shot_all)),
            "cuts_per_min": avg_cpm,
            "motion_energy": round(avg_motion, 4),
            "motion_level": "dynamic" if avg_motion >= 0.08 else ("moderate" if avg_motion >= 0.03 else "calm"),
        },
        "color_grade": {
            "brightness": eq_brightness,
            "contrast": eq_contrast,
            "saturation": eq_saturation,
            "warmth": preferred_warmth,
            "palette": all_palette[:6],
        },
        "transitions": {
            "style": "hard-cut" if pacing == "fast" else "dissolve",
            "duration": 0.0 if pacing == "fast" else 0.4,
            "note": "Rendered directly via FFmpeg (xfade/acrossfade for dissolve, fade-black, wipe-left).",
        },
        "captions": {
            "style": "bold-pop" if pacing == "fast" else "clean-rail",
            "position": "bottom",
            "note": "Default caption profile (automatic OCR/transcription of reference captions is not performed).",
        },
        "audio": {
            "avg_bpm": round(float(np.mean(all_bpms)), 1) if all_bpms else None,
            "avg_mean_volume_db": round(float(np.mean(all_lufs)), 1) if all_lufs else None,
            "music_suggested": bool(all_bpms),
        },
        "references": summaries,
    }

    (profile_dir / "profile.json").write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")
    return profile


def list_profiles() -> list[dict[str, Any]]:
    PROFILES_ROOT.mkdir(parents=True, exist_ok=True)
    items: list[dict[str, Any]] = []
    for child in PROFILES_ROOT.iterdir():
        if not child.is_dir():
            continue
        meta = child / "profile.json"
        if not meta.exists():
            continue
        try:
            items.append(json.loads(meta.read_text(encoding="utf-8")))
        except Exception:
            continue
    items.sort(key=lambda p: p.get("created_at", ""), reverse=True)
    return items


def get_profile(profile_id: str) -> dict[str, Any] | None:
    profile_dir = _safe_dir(PROFILES_ROOT, profile_id)
    meta = profile_dir / "profile.json"
    if not meta.exists():
        return None
    return json.loads(meta.read_text(encoding="utf-8"))


def update_profile(profile_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
    profile = get_profile(profile_id)
    if not profile:
        return None
    if "name" in updates and str(updates["name"]).strip():
        profile["name"] = str(updates["name"]).strip()[:80]
    if "aspect_ratio" in updates and updates["aspect_ratio"] in ASPECT_DIMENSIONS:
        profile["aspect_ratio"] = updates["aspect_ratio"]
    if isinstance(updates.get("pacing"), dict):
        p = updates["pacing"]
        if "label" in p and p["label"] in {"fast", "balanced", "slow"}:
            profile["pacing"]["label"] = p["label"]
        if "target_shot_duration" in p:
            profile["pacing"]["target_shot_duration"] = round(max(0.8, min(15.0, float(p["target_shot_duration"]))), 2)
    if isinstance(updates.get("color_grade"), dict):
        c = updates["color_grade"]
        if "brightness" in c:
            profile["color_grade"]["brightness"] = round(max(-0.3, min(0.3, float(c["brightness"]))), 3)
        if "contrast" in c:
            profile["color_grade"]["contrast"] = round(max(0.5, min(1.8, float(c["contrast"]))), 3)
        if "saturation" in c:
            profile["color_grade"]["saturation"] = round(max(0.0, min(2.0, float(c["saturation"]))), 3)
        if "warmth" in c and c["warmth"] in {"warm", "neutral", "cool"}:
            profile["color_grade"]["warmth"] = c["warmth"]
    if isinstance(updates.get("transitions"), dict):
        tr = updates["transitions"]
        if tr.get("style") in ALLOWED_TRANSITIONS:
            profile["transitions"]["style"] = tr["style"]
        if "duration" in tr:
            profile["transitions"]["duration"] = round(max(0.0, min(1.0, float(tr["duration"]))), 2)
    if isinstance(updates.get("captions"), dict) and updates["captions"].get("style"):
        profile["captions"]["style"] = str(updates["captions"]["style"])[:40]

    profile["updated_at"] = _now_iso()
    profile_dir = _safe_dir(PROFILES_ROOT, profile_id)
    (profile_dir / "profile.json").write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")
    return profile


def delete_profile(profile_id: str) -> bool:
    profile_dir = _safe_dir(PROFILES_ROOT, profile_id)
    if not profile_dir.exists():
        return False
    shutil.rmtree(profile_dir, ignore_errors=True)
    return True


def get_preview_image(profile_id: str, filename: str) -> Path | None:
    if not PREVIEW_NAME_RE.match(filename):
        raise ValueError("Invalid preview filename.")
    profile_dir = _safe_dir(PROFILES_ROOT, profile_id)
    target = (profile_dir / "previews" / filename).resolve()
    if profile_dir not in target.parents or not target.exists():
        return None
    return target


def allocate_edit_dir() -> tuple[str, Path]:
    edit_id = _make_id("edit")
    edit_dir = _safe_dir(EDITS_ROOT, edit_id)
    (edit_dir / "raw").mkdir(parents=True, exist_ok=True)
    return edit_id, edit_dir


def _save_edit_job(job: dict[str, Any]) -> None:
    edit_dir = _safe_dir(EDITS_ROOT, job["edit_id"])
    edit_dir.mkdir(parents=True, exist_ok=True)
    job["updated_at"] = _now_iso()
    (edit_dir / "job.json").write_text(json.dumps(job, indent=2, ensure_ascii=False), encoding="utf-8")


def _update_edit_job(edit_id: str, **updates: Any) -> dict[str, Any]:
    with _lock:
        job = _edit_jobs[edit_id]
        job.update(updates)
        _save_edit_job(job)
        return dict(job)


def _append_edit_log(edit_id: str, line: str) -> None:
    cleaned = line.strip()
    if not cleaned:
        return
    with _lock:
        job = _edit_jobs[edit_id]
        logs = job.setdefault("logs", [])
        logs.append(cleaned)
        if len(logs) > 40:
            del logs[:-40]
        _save_edit_job(job)


def _score_video_windows(path: Path, duration: float, window_dur: float, source_start: float = 0.0) -> list[dict[str, Any]]:
    """Score candidate time windows by motion energy, visual detail, and exposure.

    Uses lightweight FFmpeg grayscale sampling + NumPy so flat/black/frozen intros
    are ranked below active, well-exposed footage.
    """
    duration = max(0.5, duration)
    # Keep the low-resolution frame sample bounded for long recordings. Each
    # chunk is scored independently and candidate timestamps remain source based.
    if duration > 60.0:
        all_candidates: list[dict[str, Any]] = []
        offset = 0.0
        while offset < duration:
            chunk_duration = min(60.0, duration - offset)
            all_candidates.extend(
                _score_video_windows(path, chunk_duration, window_dur, source_start + offset)
            )
            offset += chunk_duration
        return all_candidates
    window_dur = max(0.8, min(duration, window_dur))
    step = max(0.5, window_dur * 0.75)

    with _tmp_frames_dir(path.parent) as tmp:
        proc = subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                *( ["-ss", f"{source_start:.3f}"] if source_start > 0 else [] ),
                "-i", str(path), "-t", f"{duration:.3f}",
                "-vf", "fps=2,scale=96:-2",
                str(tmp / "s_%03d.png"),
            ],
            capture_output=True,
            text=True,
        )
        frames = sorted(tmp.glob("s_*.png"))
        if proc.returncode != 0 or len(frames) < 2:
            return [{
                "start": round(source_start, 2),
                "end": round(source_start + window_dur, 2),
                "score": 0.5,
                "motion": 0.0,
                "detail": 0.0,
                "reason": "Full clip fallback",
            }]

        grays: list[np.ndarray] = []
        for fp in frames:
            with Image.open(fp) as im:
                grays.append(np.asarray(im.convert("L"), dtype=np.float32) / 255.0)

        fps_actual = len(grays) / duration
        candidates: list[dict[str, Any]] = []
        start = 0.0
        while start + 0.4 < duration:
            end = min(duration, start + window_dur)
            i0 = max(0, min(len(grays) - 1, int(start * fps_actual)))
            i1 = max(i0 + 1, min(len(grays), int(np.ceil(end * fps_actual))))
            sub = grays[i0:i1]
            if not sub:
                break

            mean_luma = float(np.mean([g.mean() for g in sub]))
            # Exposure score: peaks near mid-tone 0.48, penalizes pure black/white
            exposure_score = float(np.clip(1.0 - abs(mean_luma - 0.48) * 2.1, 0.0, 1.0))

            # Visual detail / sharpness proxy via mean spatial gradient magnitude
            grads = []
            for g in sub[:: max(1, len(sub) // 3)]:
                gx = np.abs(np.diff(g, axis=1)).mean() if g.shape[1] > 1 else 0.0
                gy = np.abs(np.diff(g, axis=0)).mean() if g.shape[0] > 1 else 0.0
                grads.append(gx + gy)
            detail = float(np.mean(grads))
            detail_score = float(np.clip(detail * 12.0, 0.0, 1.0))

            # Motion score from frame-to-frame difference
            diffs = [float(np.abs(sub[k] - sub[k - 1]).mean()) for k in range(1, len(sub))]
            motion = float(np.mean(diffs)) if diffs else 0.0
            motion_score = float(np.clip(motion * 10.0, 0.0, 1.0))

            score = round(0.40 * motion_score + 0.35 * detail_score + 0.25 * exposure_score, 3)
            if score >= 0.65:
                reason = "High motion & crisp detail"
            elif mean_luma < 0.08:
                reason = "Very dark frame (deprioritised)"
            elif motion_score >= 0.4:
                reason = "Good motion energy"
            elif detail_score >= 0.4:
                reason = "Strong visual detail"
            else:
                reason = "Balanced exposure"

            candidates.append({
                "start": round(start + source_start, 2),
                "end": round(end + source_start, 2),
                "score": score,
                "motion": round(motion, 4),
                "detail": round(detail, 4),
                "reason": reason,
            })
            if end >= duration:
                break
            start += step

        return candidates or [{
            "start": round(source_start, 2),
            "end": round(source_start + window_dur, 2),
            "score": 0.5,
            "motion": 0.0,
            "detail": 0.0,
            "reason": "Full clip fallback",
        }]


def _select_best_non_overlapping(candidates: list[dict[str, Any]], max_count: int = 3) -> list[dict[str, Any]]:
    ranked = sorted(candidates, key=lambda c: c["score"], reverse=True)
    picked: list[dict[str, Any]] = []
    for cand in ranked:
        if len(picked) >= max_count:
            break
        overlaps = any(
            not (cand["end"] <= p["start"] + 0.15 or cand["start"] >= p["end"] - 0.15)
            for p in picked
        )
        if not overlaps:
            picked.append(cand)
    # If the highest-scoring window sat squarely in the middle of a short clip
    # and blocked both neighbours, allow the next-best window with distinct start/end.
    if len(picked) < min(2, len(ranked)):
        for cand in ranked:
            if cand in picked:
                continue
            if all(abs(cand["start"] - p["start"]) >= 0.8 for p in picked):
                picked.append(cand)
            if len(picked) >= max_count:
                break
    # Keep natural chronological order inside the same clip
    picked.sort(key=lambda c: c["start"])
    return picked


def create_edit_plan(
    *,
    edit_id: str,
    profile_id: str,
    raw_clips: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build an intelligent editable timeline plan applying a saved Style Profile to raw clips."""
    profile = get_profile(profile_id)
    if not profile:
        raise ValueError("Selected style profile was not found.")
    if not raw_clips:
        raise ValueError("Upload at least 1 raw video clip.")

    target_shot = max(1.0, float(profile["pacing"]["target_shot_duration"]))
    trans_style = profile.get("transitions", {}).get("style", "clean-cut")
    if trans_style not in ALLOWED_TRANSITIONS:
        trans_style = "clean-cut"
    trans_dur = float(profile.get("transitions", {}).get("duration", 0.35 if trans_style in XFADE_MAP else 0.0))

    raw_segments: list[dict[str, Any]] = []
    for clip in raw_clips:
        raw_path = (_safe_dir(EDITS_ROOT, edit_id) / "raw" / clip["filename"]).resolve()
        dur = max(0.5, float(clip["meta"]["duration"]))
        if dur <= target_shot * 1.4 or not raw_path.exists():
            chosen = [{
                "start": 0.0,
                "end": round(dur, 2),
                "score": 0.7,
                "reason": "Full clip fits target shot pacing",
            }]
        else:
            candidates = _score_video_windows(raw_path, dur, target_shot)
            chosen = _select_best_non_overlapping(candidates, max_count=min(4, max(2, int(dur // target_shot))))

        for c in chosen:
            seg_len = round(c["end"] - c["start"], 2)
            raw_segments.append({
                "clip_file": clip["filename"],
                "original_name": clip["original_name"],
                "source_start": c["start"],
                "source_end": c["end"],
                "duration": seg_len,
                "has_audio": clip["meta"]["has_audio"],
                "transition": trans_style,
                "transition_duration": round(trans_dur, 2),
                "score": c["score"],
                "reason": c["reason"],
            })

    # Place highest-scoring shot first as the hook when multiple clips exist
    if len(raw_segments) > 1:
        best_idx = max(range(len(raw_segments)), key=lambda i: raw_segments[i]["score"])
        if best_idx > 0:
            hook = raw_segments.pop(best_idx)
            raw_segments.insert(0, hook)

    segments: list[dict[str, Any]] = []
    cursor = 0.0
    for idx, seg in enumerate(raw_segments, start=1):
        seg["id"] = f"seg-{idx:02d}"
        seg["timeline_start"] = round(cursor, 2)
        segments.append(seg)
        cursor += seg["duration"]

    job: dict[str, Any] = {
        "edit_id": edit_id,
        "profile_id": profile_id,
        "profile_name": profile["name"],
        "status": "planned",
        "progress": 10,
        "stage": "Edit plan ready — review, reorder, trim, or export",
        "error": None,
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "raw_clips": raw_clips,
        "segments": segments,
        "total_duration": round(cursor, 2),
        "aspect_ratio": profile["aspect_ratio"],
        "resolution": "1080p",
        "color_grade": profile["color_grade"],
        "transition_style": trans_style,
        "transition_duration": round(trans_dur, 2),
        "output": None,
        "logs": [
            f"Applied style profile '{profile['name']}' (target shot {target_shot}s, {profile['pacing']['label']}, transition={trans_style}).",
            f"Intelligently selected {len(segments)} segments ({round(cursor, 2)}s total) using motion/detail/exposure scoring.",
        ],
    }

    with _lock:
        _edit_jobs[edit_id] = job
        _save_edit_job(job)
    return dict(job)


def get_edit_job(edit_id: str) -> dict[str, Any] | None:
    edit_dir = _safe_dir(EDITS_ROOT, edit_id)
    with _lock:
        if edit_id in _edit_jobs:
            return dict(_edit_jobs[edit_id])
    meta = edit_dir / "job.json"
    if meta.exists():
        data = json.loads(meta.read_text(encoding="utf-8"))
        if data.get("status") in {"queued", "rendering"}:
            data["status"] = "failed"
            data["stage"] = "Interrupted"
            data["error"] = "Render interrupted by server restart."
        with _lock:
            _edit_jobs[edit_id] = data
        return dict(data)
    return None


def list_edit_jobs(limit: int = 20) -> list[dict[str, Any]]:
    EDITS_ROOT.mkdir(parents=True, exist_ok=True)
    items: list[dict[str, Any]] = []
    for child in EDITS_ROOT.iterdir():
        if not child.is_dir():
            continue
        meta = child / "job.json"
        if not meta.exists():
            continue
        try:
            with _lock:
                data = dict(_edit_jobs.get(child.name) or json.loads(meta.read_text(encoding="utf-8")))
            items.append(data)
        except Exception:
            continue
    items.sort(key=lambda j: j.get("created_at", ""), reverse=True)
    return items[:limit]


def queue_edit_render(
    edit_id: str,
    *,
    segments: list[dict[str, Any]] | None = None,
    aspect_ratio: str | None = None,
    resolution: str | None = None,
) -> dict[str, Any]:
    job = get_edit_job(edit_id)
    if not job:
        raise ValueError("Edit job not found.")

    if segments is not None:
        if not segments:
            raise ValueError("Timeline must contain at least one clip segment.")
        allowed_files = {c["filename"]: c for c in job["raw_clips"]}
        cleaned: list[dict[str, Any]] = []
        cursor = 0.0
        for idx, seg in enumerate(segments, start=1):
            fname = seg.get("clip_file", "")
            if fname not in allowed_files:
                raise ValueError(f"Unknown clip reference: {fname}")
            clip_dur = float(allowed_files[fname]["meta"]["duration"])
            s_start = max(0.0, min(clip_dur - 0.2, float(seg.get("source_start", 0.0))))
            s_end = max(s_start + 0.2, min(clip_dur, float(seg.get("source_end", clip_dur))))
            dur = round(s_end - s_start, 2)
            cleaned.append({
                "id": f"seg-{idx:02d}",
                "clip_file": fname,
                "original_name": allowed_files[fname]["original_name"],
                "source_start": round(s_start, 2),
                "source_end": round(s_end, 2),
                "duration": dur,
                "timeline_start": round(cursor, 2),
                "has_audio": allowed_files[fname]["meta"]["has_audio"],
                "transition": str(seg.get("transition", "clean-cut"))[:30],
                "transition_duration": round(max(0.0, min(1.0, float(seg.get("transition_duration", 0.35)))), 2),
                "score": seg.get("score"),
                "reason": seg.get("reason", ""),
            })
            cursor += dur
        job["segments"] = cleaned
        job["total_duration"] = round(cursor, 2)

    if aspect_ratio in ASPECT_DIMENSIONS:
        job["aspect_ratio"] = aspect_ratio
    if resolution in RESOLUTION_SCALES:
        job["resolution"] = resolution

    # Refresh color grade & transition defaults from profile if still present
    profile = get_profile(job["profile_id"])
    if profile:
        job["color_grade"] = profile["color_grade"]
        job["transition_style"] = profile.get("transitions", {}).get("style", "clean-cut")
        job["transition_duration"] = float(profile.get("transitions", {}).get("duration", 0.35))

    job["status"] = "queued"
    job["progress"] = 15
    job["stage"] = "Queued for export"
    job["error"] = None
    with _lock:
        _edit_jobs[edit_id] = job
        _save_edit_job(job)

    _ensure_worker()
    _edit_queue.put(edit_id)
    return dict(job)


def _run_edit_render(edit_id: str) -> None:
    try:
        job = get_edit_job(edit_id)
        if not job:
            return
        edit_dir = _safe_dir(EDITS_ROOT, edit_id)
        raw_dir = edit_dir / "raw"
        out_dir = edit_dir / "out"
        parts_dir = edit_dir / ".parts"
        out_dir.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(parts_dir, ignore_errors=True)
        parts_dir.mkdir(parents=True, exist_ok=True)

        _update_edit_job(edit_id, status="rendering", progress=20, stage="Rendering edited clips")

        base_w, base_h = ASPECT_DIMENSIONS.get(job["aspect_ratio"], (1080, 1920))
        scale = RESOLUTION_SCALES.get(job.get("resolution", "1080p"), 1.0)
        out_w = int(round(base_w * scale / 2) * 2)
        out_h = int(round(base_h * scale / 2) * 2)

        grade = job.get("color_grade") or {}
        eq_b = float(grade.get("brightness", 0.0))
        eq_c = float(grade.get("contrast", 1.0))
        eq_s = float(grade.get("saturation", 1.0))
        warmth = grade.get("warmth", "neutral")
        cb_filter = ""
        if warmth == "warm":
            cb_filter = ",colorbalance=rs=0.06:gs=0.01:bs=-0.06:rm=0.08:gm=0.02:bm=-0.08:rh=0.04:bh=-0.04"
        elif warmth == "cool":
            cb_filter = ",colorbalance=rs=-0.06:gs=0.0:bs=0.06:rm=-0.08:gm=0.0:bm=0.08:rh=-0.04:bh=0.04"
        vf = (
            f"scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
            f"crop={out_w}:{out_h},"
            f"eq=brightness={eq_b:.3f}:contrast={eq_c:.3f}:saturation={eq_s:.3f}"
            f"{cb_filter},"
            f"fps=30,format=yuv420p"
        )

        segments = job["segments"]
        part_files: list[Path] = []
        for idx, seg in enumerate(segments, start=1):
            src = (raw_dir / seg["clip_file"]).resolve()
            if raw_dir.resolve() not in src.parents:
                raise ValueError("Invalid clip path.")
            part = parts_dir / f"part-{idx:03d}.mp4"
            dur = max(0.2, float(seg["source_end"]) - float(seg["source_start"]))
            _append_edit_log(edit_id, f"Segment {idx}/{len(segments)}: {seg['original_name']} ({seg['source_start']}s–{seg['source_end']}s)")

            if seg.get("has_audio"):
                cmd = [
                    "ffmpeg", "-y", "-v", "error",
                    "-ss", f"{seg['source_start']:.3f}",
                    "-t", f"{dur:.3f}",
                    "-i", str(src),
                    "-vf", vf,
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
                    str(part),
                ]
            else:
                cmd = [
                    "ffmpeg", "-y", "-v", "error",
                    "-ss", f"{seg['source_start']:.3f}",
                    "-t", f"{dur:.3f}",
                    "-i", str(src),
                    "-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
                    "-vf", vf,
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
                    str(part),
                ]

            proc = subprocess.run(cmd, capture_output=True, text=True)
            if proc.returncode != 0 or not part.exists():
                raise RuntimeError(f"Failed rendering segment {idx}: {(proc.stderr or '')[-400:]}")
            part_files.append(part)
            pct = 20 + int(65 * (idx / len(segments)))
            _update_edit_job(edit_id, progress=pct, stage=f"Rendered segment {idx} of {len(segments)}")

        _update_edit_job(edit_id, progress=88, stage="Applying transitions and exporting MP4")
        final_mp4 = out_dir / "export.mp4"
        use_xfade = any(s.get("transition") in XFADE_MAP for s in segments[:-1]) and len(part_files) > 1

        if use_xfade:
            _append_edit_log(edit_id, "Applying real FFmpeg xfade/acrossfade transitions...")
            inputs: list[str] = []
            for p in part_files:
                inputs.extend(["-i", str(p)])

            part_durs = [max(0.4, probe_video(p)["duration"]) for p in part_files]
            v_filters: list[str] = []
            a_filters: list[str] = []
            v_curr = "0:v"
            a_curr = "0:a"
            running_dur = part_durs[0]

            for i in range(1, len(part_files)):
                prev_seg = segments[i - 1]
                t_style = prev_seg.get("transition", "clean-cut")
                xf_name = XFADE_MAP.get(t_style, "fade")
                req_d = float(prev_seg.get("transition_duration") or job.get("transition_duration") or 0.35)
                if t_style not in XFADE_MAP:
                    req_d = 0.04  # near-instant cut inside xfade chain
                td = max(0.04, min(req_d, running_dur * 0.4, part_durs[i] * 0.4))
                offset = max(0.0, running_dur - td)
                v_out = f"v{i}"
                a_out = f"a{i}"
                v_filters.append(f"[{v_curr}][{i}:v]xfade=transition={xf_name}:duration={td:.3f}:offset={offset:.3f}[{v_out}]")
                a_filters.append(f"[{a_curr}][{i}:a]acrossfade=d={td:.3f}:c1=tri:c2=tri[{a_out}]")
                v_curr = v_out
                a_curr = a_out
                running_dur = offset + part_durs[i]

            fc = ";".join(v_filters + a_filters)
            proc = subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    *inputs,
                    "-filter_complex", fc,
                    "-map", f"[{v_curr}]", "-map", f"[{a_curr}]",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
                    "-movflags", "+faststart",
                    str(final_mp4),
                ],
                capture_output=True,
                text=True,
            )
        else:
            concat_list = parts_dir / "concat.txt"
            concat_lines = [f"file '{p.as_posix()}'" for p in part_files]
            concat_list.write_text("\n".join(concat_lines), encoding="utf-8")
            proc = subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-f", "concat", "-safe", "0",
                    "-i", str(concat_list),
                    "-c", "copy",
                    "-movflags", "+faststart",
                    str(final_mp4),
                ],
                capture_output=True,
                text=True,
            )
        if proc.returncode != 0 or not final_mp4.exists():
            raise RuntimeError(f"Transition/export failed: {(proc.stderr or '')[-400:]}")

        shutil.rmtree(parts_dir, ignore_errors=True)
        meta = probe_video(final_mp4)
        output_info = {
            "filename": f"framelab-{edit_id}.mp4",
            "width": meta["width"],
            "height": meta["height"],
            "duration": meta["duration"],
            "size_bytes": meta["size_bytes"],
            "preview_url": f"/api/style/edits/{edit_id}/preview",
            "download_url": f"/api/style/edits/{edit_id}/download",
        }
        _append_edit_log(edit_id, f"Exported {output_info['width']}x{output_info['height']}, {output_info['duration']}s")
        _update_edit_job(edit_id, status="completed", progress=100, stage="Export complete", output=output_info, error=None)
    except Exception as exc:
        _append_edit_log(edit_id, f"Error: {exc}")
        _update_edit_job(edit_id, status="failed", stage="Export failed", error=str(exc))


def get_edit_output_file(edit_id: str) -> Path | None:
    job = get_edit_job(edit_id)
    if not job or job.get("status") != "completed":
        return None
    edit_dir = _safe_dir(EDITS_ROOT, edit_id)
    out = (edit_dir / "out" / "export.mp4").resolve()
    if edit_dir not in out.parents or not out.exists():
        return None
    return out

