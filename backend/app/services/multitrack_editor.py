"""Phase 3: Manual Multi-Track Video Editor service.

Provides persistent multi-track projects (V1-V3, A1-A3, T1-T2), media asset
importing (video, image, audio), and real FFmpeg multi-track compositing export
with trims, overlays, transitions, volume, audio fades, and text/subtitles.

All data lives inside:
    workspace/projects/<project_id>/
        project.json
        assets/*
        out/export.mp4
"""

from __future__ import annotations

import json
import os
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

REPO_ROOT = Path(__file__).resolve().parents[3]
PROJECTS_ROOT = data_root(REPO_ROOT) / "projects"

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{4,48}$")
ASSET_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,64}$")

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".ogg", ".flac"}
ALLOWED_EXTS = VIDEO_EXTS | IMAGE_EXTS | AUDIO_EXTS

MAX_ASSET_BYTES = 150 * 1024 * 1024  # 150 MB per file

TRACK_IDS = ["V1", "V2", "V3", "A1", "A2", "A3", "T1", "T2"]
VIDEO_TRACKS = {"V1", "V2", "V3"}
AUDIO_TRACKS = {"A1", "A2", "A3"}
TEXT_TRACKS = {"T1", "T2"}

ASPECT_DIMS = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
}
RES_SCALE = {"720p": 720 / 1080, "1080p": 1.0}

_lock = threading.Lock()
_exports: dict[str, dict[str, Any]] = {}
_export_queue: queue.Queue[str] = queue.Queue()
_worker_lock = threading.Lock()
_worker_started = False


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_id(prefix: str = "proj") -> str:
    return f"{prefix}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"


def _safe_project_dir(project_id: str) -> Path:
    if not ID_RE.match(project_id):
        raise ValueError("Invalid project ID.")
    PROJECTS_ROOT.mkdir(parents=True, exist_ok=True)
    target = (PROJECTS_ROOT / project_id).resolve()
    if PROJECTS_ROOT.resolve() not in target.parents:
        raise ValueError("Project path escapes workspace.")
    return target


def _ensure_worker() -> None:
    global _worker_started
    with _worker_lock:
        if _worker_started:
            return
        t = threading.Thread(target=_export_worker, daemon=True, name="framelab-multitrack-worker")
        t.start()
        _worker_started = True


def _export_worker() -> None:
    while True:
        project_id = _export_queue.get()
        try:
            _run_project_export(project_id)
        finally:
            _export_queue.task_done()


def create_project(name: str = "Untitled Multi-Track Project", aspect_ratio: str = "16:9", resolution: str = "720p") -> dict[str, Any]:
    if aspect_ratio not in ASPECT_DIMS:
        raise ValueError(f"Unsupported aspect ratio: {aspect_ratio}")
    if resolution not in RES_SCALE:
        raise ValueError(f"Unsupported resolution: {resolution}")

    pid = _make_id("proj")
    pdir = _safe_project_dir(pid)
    (pdir / "assets").mkdir(parents=True, exist_ok=True)
    (pdir / "out").mkdir(parents=True, exist_ok=True)

    project: dict[str, Any] = {
        "project_id": pid,
        "name": (name or "Untitled Multi-Track Project").strip()[:80],
        "aspect_ratio": aspect_ratio,
        "resolution": resolution,
        "fps": 30,
        "tracks": TRACK_IDS,
        "assets": [],
        "clips": [],
        "undo_stack": [],
        "redo_stack": [],
        "created_at": _now(),
        "updated_at": _now(),
    }
    _save_project(project)
    return project


def _save_project(project: dict[str, Any]) -> None:
    pdir = _safe_project_dir(project["project_id"])
    pdir.mkdir(parents=True, exist_ok=True)
    project["updated_at"] = _now()
    meta = pdir / "project.json"
    pending = pdir / "project.json.tmp"
    pending.write_text(json.dumps(project, indent=2, ensure_ascii=False), encoding="utf-8")
    pending.replace(meta)


def list_projects() -> list[dict[str, Any]]:
    PROJECTS_ROOT.mkdir(parents=True, exist_ok=True)
    out: list[dict[str, Any]] = []
    for child in PROJECTS_ROOT.iterdir():
        meta = child / "project.json"
        if child.is_dir() and meta.exists():
            try:
                out.append(json.loads(meta.read_text(encoding="utf-8")))
            except Exception:
                continue
    out.sort(key=lambda p: p.get("updated_at", ""), reverse=True)
    return out


def get_project(project_id: str) -> dict[str, Any] | None:
    pdir = _safe_project_dir(project_id)
    meta = pdir / "project.json"
    if not meta.exists():
        return None
    return json.loads(meta.read_text(encoding="utf-8"))


def delete_project(project_id: str) -> bool:
    pdir = _safe_project_dir(project_id)
    if not pdir.exists():
        return False
    shutil.rmtree(pdir, ignore_errors=True)
    return True


def _probe_asset(path: Path, kind: str) -> dict[str, Any]:
    if kind == "image":
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "json", str(path)],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        data = json.loads(out)
        s = (data.get("streams") or [{}])[0]
        return {"duration": 3.0, "width": int(s.get("width", 0)), "height": int(s.get("height", 0)), "has_audio": False}

    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration,size",
            "-show_entries", "stream=codec_type,width,height",
            "-of", "json",
            str(path),
        ],
        text=True,
        stderr=subprocess.DEVNULL,
    )
    data = json.loads(out)
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if kind == "video" and not v:
        raise ValueError(f"File '{path.name}' contains no video stream.")
    if kind == "audio" and not a:
        raise ValueError(f"File '{path.name}' contains no audio stream.")
    dur = float(data.get("format", {}).get("duration", 0.0) or 0.0)
    return {
        "duration": round(max(0.2, dur), 3),
        "width": int(v.get("width", 0)) if v else 0,
        "height": int(v.get("height", 0)) if v else 0,
        "has_audio": a is not None,
    }


def register_asset(project_id: str, file_path: Path, original_name: str, size_bytes: int) -> dict[str, Any]:
    project = get_project(project_id)
    if not project:
        raise ValueError("Project not found.")

    ext = file_path.suffix.lower()
    if ext in VIDEO_EXTS:
        kind = "video"
    elif ext in IMAGE_EXTS:
        kind = "image"
    elif ext in AUDIO_EXTS:
        kind = "audio"
    else:
        raise ValueError(f"Unsupported asset format: {ext}")

    meta = _probe_asset(file_path, kind)
    asset = {
        "id": _make_id("asset"),
        "filename": file_path.name,
        "original_name": original_name,
        "kind": kind,
        "size_bytes": size_bytes,
        "duration": meta["duration"],
        "width": meta["width"],
        "height": meta["height"],
        "has_audio": meta["has_audio"],
        "url": f"/api/projects/{project_id}/assets/{file_path.name}",
    }
    project.setdefault("assets", []).append(asset)
    _save_project(project)
    return asset


def get_asset_file(project_id: str, filename: str) -> Path | None:
    if not ASSET_NAME_RE.match(filename):
        raise ValueError("Invalid asset filename.")
    pdir = _safe_project_dir(project_id)
    target = (pdir / "assets" / filename).resolve()
    if pdir not in target.parents or not target.exists():
        return None
    return target


def _sanitize_clip(raw: dict[str, Any], valid_assets: set[str]) -> dict[str, Any]:
    track = raw.get("track", "V1")
    if track not in TRACK_IDS:
        raise ValueError(f"Invalid track: {track}")
    kind = raw.get("kind", "text" if track in TEXT_TRACKS else "video")
    asset_id = raw.get("asset_id")
    if track not in TEXT_TRACKS and asset_id not in valid_assets:
        raise ValueError(f"Clip references unknown asset: {asset_id}")

    t_start = max(0.0, float(raw.get("timeline_start", 0.0)))
    dur = max(0.2, min(600.0, float(raw.get("duration", 3.0))))
    s_start = max(0.0, float(raw.get("source_start", 0.0)))
    s_end = max(s_start + 0.2, float(raw.get("source_end", s_start + dur)))

    is_overlay = track in {"V2", "V3"}
    default_x = 0.54 if is_overlay else 0.0
    default_y = 0.05 if is_overlay else 0.0
    default_scale = 0.42 if is_overlay else 1.0

    pos_x = round(max(0.0, min(0.95, float(raw.get("pos_x", default_x)))), 3)
    pos_y = round(max(0.0, min(0.95, float(raw.get("pos_y", default_y)))), 3)
    scale = round(max(0.1, min(1.5, float(raw.get("scale", default_scale)))), 3)
    opacity = round(max(0.0, min(1.0, float(raw.get("opacity", 1.0)))), 2)

    kf_enabled = bool(raw.get("kf_enabled", False))
    kf_end_x = round(max(0.0, min(0.95, float(raw.get("kf_end_x", pos_x)))), 3)
    kf_end_y = round(max(0.0, min(0.95, float(raw.get("kf_end_y", pos_y)))), 3)
    kf_end_scale = round(max(0.1, min(1.5, float(raw.get("kf_end_scale", scale)))), 3)
    kf_end_opacity = round(max(0.0, min(1.0, float(raw.get("kf_end_opacity", opacity)))), 2)

    return {
        "id": str(raw.get("id") or _make_id("clip"))[:64],
        "asset_id": asset_id,
        "label": str(raw.get("label") or raw.get("text") or "Clip")[:80],
        "kind": kind,
        "track": track,
        "timeline_start": round(t_start, 3),
        "duration": round(dur, 3),
        "source_start": round(s_start, 3),
        "source_end": round(s_end, 3),
        "volume": round(max(0.0, min(2.0, float(raw.get("volume", 1.0)))), 2),
        "fade_in": round(max(0.0, min(5.0, float(raw.get("fade_in", 0.0)))), 2),
        "fade_out": round(max(0.0, min(5.0, float(raw.get("fade_out", 0.0)))), 2),
        "transition": str(raw.get("transition", "none"))[:24],
        "transition_duration": round(max(0.0, min(2.0, float(raw.get("transition_duration", 0.35)))), 2),
        "pos_x": pos_x,
        "pos_y": pos_y,
        "scale": scale,
        "opacity": opacity,
        "kf_enabled": kf_enabled,
        "kf_end_x": kf_end_x,
        "kf_end_y": kf_end_y,
        "kf_end_scale": kf_end_scale,
        "kf_end_opacity": kf_end_opacity,
        "text": str(raw.get("text", ""))[:300],
        "font_size": int(max(16, min(140, int(raw.get("font_size", 42))))),
        "color": str(raw.get("color", "#ffffff"))[:16],
    }


def update_project(project_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
    project = get_project(project_id)
    if not project:
        return None
    if "name" in updates and str(updates["name"]).strip():
        project["name"] = str(updates["name"]).strip()[:80]
    if updates.get("aspect_ratio") in ASPECT_DIMS:
        project["aspect_ratio"] = updates["aspect_ratio"]
    if updates.get("resolution") in RES_SCALE:
        project["resolution"] = updates["resolution"]
    valid_assets = {a["id"] for a in project.get("assets", [])}
    if "clips" in updates and isinstance(updates["clips"], list):
        project["clips"] = [_sanitize_clip(c, valid_assets) for c in updates["clips"]]
    if "undo_stack" in updates and isinstance(updates["undo_stack"], list):
        project["undo_stack"] = _normalize_history_stack(updates["undo_stack"], valid_assets)
    if "redo_stack" in updates and isinstance(updates["redo_stack"], list):
        project["redo_stack"] = _normalize_history_stack(updates["redo_stack"], valid_assets)
    _save_project(project)
    return project


def _normalize_history_stack(stack: list[Any], valid_assets: set[str]) -> list[str]:
    """Keep only valid, canonical timeline snapshots and remove consecutive duplicates."""
    if not isinstance(stack, list):
        return []
    normalized: list[str] = []
    for value in stack[-100:]:
        try:
            raw_clips = json.loads(value) if isinstance(value, str) else value
            if not isinstance(raw_clips, list):
                continue
            clips = [_sanitize_clip(clip, valid_assets) for clip in raw_clips if isinstance(clip, dict)]
            if len(clips) != len(raw_clips):
                continue
            snapshot = json.dumps(clips, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        if not normalized or normalized[-1] != snapshot:
            normalized.append(snapshot)
    return normalized[-25:]


def apply_history(project_id: str, action: str) -> dict[str, Any] | None:
    """Apply one persisted undo/redo step and save both the timeline and history atomically."""
    if action not in {"undo", "redo"}:
        raise ValueError("History action must be 'undo' or 'redo'.")
    project = get_project(project_id)
    if not project:
        return None

    valid_assets = {asset["id"] for asset in project.get("assets", [])}
    source_key = "undo_stack" if action == "undo" else "redo_stack"
    target_key = "redo_stack" if action == "undo" else "undo_stack"
    source = _normalize_history_stack(project.get(source_key, []), valid_assets)
    target = _normalize_history_stack(project.get(target_key, []), valid_assets)
    current = _normalize_history_stack([project.get("clips", [])], valid_assets)
    if not current:
        current = ["[]"]

    while source:
        candidate = source.pop()
        if candidate == current[0]:
            continue
        target.append(current[0])
        project["clips"] = json.loads(candidate)
        project[source_key] = source[-25:]
        project[target_key] = target[-25:]
        _save_project(project)
        return project

    project[source_key] = []
    project[target_key] = target[-25:]
    _save_project(project)
    return project


def get_export_status(project_id: str) -> dict[str, Any]:
    _safe_project_dir(project_id)
    with _lock:
        if project_id in _exports:
            return dict(_exports[project_id])
    out_file = _safe_project_dir(project_id) / "out" / "export.mp4"
    if out_file.exists():
        meta = _probe_asset(out_file, "video")
        return {
            "project_id": project_id,
            "status": "completed",
            "progress": 100,
            "stage": "Export complete",
            "error": None,
            "output": {
                "filename": f"framelab-{project_id}.mp4",
                "duration": meta["duration"],
                "width": meta["width"],
                "height": meta["height"],
                "size_bytes": out_file.stat().st_size,
                "preview_url": f"/api/projects/{project_id}/export/preview",
                "download_url": f"/api/projects/{project_id}/export/download",
            },
            "logs": ["Previous export found on disk."],
        }
    return {"project_id": project_id, "status": "idle", "progress": 0, "stage": "Ready to export", "error": None, "output": None, "logs": []}


def queue_project_export(project_id: str) -> dict[str, Any]:
    project = get_project(project_id)
    if not project:
        raise ValueError("Project not found.")
    if not project.get("clips"):
        raise ValueError("Add at least one clip to the timeline before exporting.")

    state = {
        "project_id": project_id,
        "status": "queued",
        "progress": 5,
        "stage": "Queued for multi-track export",
        "error": None,
        "output": None,
        "logs": ["Export queued."],
    }
    with _lock:
        _exports[project_id] = state
    _ensure_worker()
    _export_queue.put(project_id)
    return dict(state)


def _set_export(project_id: str, **updates: Any) -> None:
    with _lock:
        state = _exports.get(project_id)
        if state is None:
            return
        state.update(updates)


def _log_export(project_id: str, line: str) -> None:
    with _lock:
        state = _exports.get(project_id)
        if state is None:
            return
        logs = state.setdefault("logs", [])
        logs.append(line.strip())
        if len(logs) > 40:
            del logs[:-40]


def _escape_drawtext_path(path: Path) -> str:
    # Escape Windows backslashes and drive colon for FFmpeg drawtext textfile=/fontfile=
    return path.as_posix().replace(":", r"\:")


def _has_tamil(text: str) -> bool:
    return any("\u0b80" <= ch <= "\u0bff" for ch in text)


def _hex_to_ass_color(hex_color: str, alpha: str = "00") -> str:
    raw = str(hex_color or "#ffffff").strip().lstrip("#")
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    if len(raw) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in raw):
        raw = "FFFFFF"
    rr, gg, bb = raw[0:2], raw[2:4], raw[4:6]
    return f"&H{alpha}{bb}{gg}{rr}".upper()


def _fmt_ass_time(sec: float) -> str:
    s = max(0.0, float(sec))
    h = int(s // 3600)
    m = int((s % 3600) // 60)
    rem = s % 60
    return f"{h}:{m:02d}:{rem:05.2f}"


def _escape_ass_text(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\r\n", r"\N").replace("\n", r"\N")


def _select_tamil_font_name() -> str:
    configured_font = os.environ.get("FRAMELAB_TAMIL_FONT_PATH")
    if configured_font and Path(configured_font).is_file():
        return "Noto Sans Tamil"
    if Path("C:/Windows/Fonts/Nirmala.ttc").exists():
        return "Nirmala UI"
    if Path("C:/Windows/Fonts/latha.ttf").exists():
        return "Latha"
    return "Nirmala UI"


def _write_tamil_ass(ass_path: Path, t_clips: list[dict[str, Any]], out_w: int, out_h: int) -> None:
    """Write an ASS v4+ subtitle file so libass/HarfBuzz shapes Tamil split matras and conjuncts accurately."""
    font_name = _select_tamil_font_name()
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {out_w}",
        f"PlayResY: {out_h}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
    ]
    events: list[str] = []
    for k, c in enumerate(t_clips):
        style_name = f"Tamil{k}"
        fsize = int(c.get("font_size", 42 if c["track"] == "T2" else 30))
        color = _hex_to_ass_color(c.get("color", "#ffffff"), alpha="00")
        box_bg = "&H73000000"  # ~55% opaque black box matching drawtext
        align = 2 if c["track"] == "T1" else 5
        margin_v = 54 if c["track"] == "T1" else 0
        lines.append(
            f"Style: {style_name},{font_name},{fsize},{color},{color},{box_bg},{box_bg},0,0,0,0,100,100,0,0,3,12,0,{align},24,24,{margin_v},1"
        )
        t_start = max(0.0, float(c["timeline_start"]))
        t_end = t_start + max(0.2, float(c["duration"]))
        # Pad each line with a non-breaking space so libass BorderStyle=3 pills have clean horizontal breathing room.
        padded_lines = [f"\u00a0{ln}\u00a0" for ln in c["text"].strip().splitlines()] or ["\u00a0"]
        body = _escape_ass_text("\n".join(padded_lines))
        events.append(f"Dialogue: 0,{_fmt_ass_time(t_start)},{_fmt_ass_time(t_end)},{style_name},,0,0,0,,{body}")
    lines.append("")
    lines.append("[Events]")
    lines.append("Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text")
    lines.extend(events)
    ass_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _resolve_fontfile(text: str) -> str:
    """Pick an explicit font file so FFmpeg drawtext never relies on fontconfig on Windows."""
    has_tamil = _has_tamil(text)
    configured_font = os.environ.get("FRAMELAB_TAMIL_FONT_PATH")
    if has_tamil and configured_font and Path(configured_font).is_file():
        return f"fontfile='{_escape_drawtext_path(Path(configured_font))}':text_shaping=1:"
    candidates = (
        [
            Path("C:/Windows/Fonts/Nirmala.ttc"),
            Path("C:/Windows/Fonts/latha.ttf"),
            Path("C:/Windows/Fonts/lathab.ttf"),
            Path("C:/Windows/Fonts/Nirmala.ttf"),
        ]
        if has_tamil
        else [
            Path("C:/Windows/Fonts/arial.ttf"),
            Path("C:/Windows/Fonts/segoeui.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        ]
    )
    for cand in candidates:
        if cand.exists():
            shaping = "text_shaping=1:" if has_tamil else ""
            return f"fontfile='{_escape_drawtext_path(cand)}':{shaping}"
    return ""


def _run_project_export(project_id: str) -> None:
    try:
        project = get_project(project_id)
        if not project:
            return
        pdir = _safe_project_dir(project_id)
        assets_dir = pdir / "assets"
        out_dir = pdir / "out"
        txt_dir = pdir / ".txt"
        out_dir.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(txt_dir, ignore_errors=True)
        txt_dir.mkdir(parents=True, exist_ok=True)

        _set_export(project_id, status="rendering", progress=15, stage="Building multi-track filter graph")

        base_w, base_h = ASPECT_DIMS.get(project.get("aspect_ratio", "16:9"), (1920, 1080))
        scale = RES_SCALE.get(project.get("resolution", "720p"), 720 / 1080)
        out_w = int(round(base_w * scale / 2) * 2)
        out_h = int(round(base_h * scale / 2) * 2)

        clips = project.get("clips", [])
        assets_map = {a["id"]: a for a in project.get("assets", [])}
        total_dur = max(1.0, max(c["timeline_start"] + c["duration"] for c in clips))

        inputs: list[str] = ["-f", "lavfi", "-i", f"color=c=black:s={out_w}x{out_h}:r=30:d={total_dur:.3f}"]
        v_filters: list[str] = []
        a_filters: list[str] = []
        v_curr = "0:v"
        a_inputs: list[str] = []

        # Ordered video layers: V1 bottom -> V2 -> V3 top
        v_clips = sorted(
            [c for c in clips if c["track"] in VIDEO_TRACKS],
            key=lambda c: (VIDEO_TRACKS_ORDER(c["track"]), c["timeline_start"]),
        )
        # Audio clips: A1-A3 plus audio from video clips
        a_clips = [c for c in clips if c["track"] in AUDIO_TRACKS]

        input_idx = 1
        for i, c in enumerate(v_clips):
            asset = assets_map.get(c["asset_id"])
            if not asset:
                continue
            src = (assets_dir / asset["filename"]).resolve()
            if assets_dir.resolve() not in src.parents:
                continue

            dur = max(0.2, float(c["duration"]))
            t_start = max(0.0, float(c["timeline_start"]))
            t_end = t_start + dur
            s_start = max(0.0, float(c.get("source_start", 0.0)))

            if asset["kind"] == "image":
                inputs.extend(["-loop", "1", "-t", f"{dur:.3f}", "-i", str(src)])
            else:
                inputs.extend(["-ss", f"{s_start:.3f}", "-t", f"{dur:.3f}", "-i", str(src)])

            # Transform, opacity, transitions, and keyframe animation
            is_overlay = c["track"] != "V1"
            clip_scale = float(c.get("scale", 0.42 if is_overlay else 1.0))
            layer_w = max(16, int(round(out_w * clip_scale / 2)) * 2)
            layer_h = max(16, int(round(out_h * clip_scale / 2)) * 2)
            pos_x = float(c.get("pos_x", 0.54 if is_overlay else 0.0))
            pos_y = float(c.get("pos_y", 0.05 if is_overlay else 0.0))
            opacity = float(c.get("opacity", 1.0))
            kf_enabled = bool(c.get("kf_enabled", False))

            chain = (
                f"[{input_idx}:v]scale={layer_w}:{layer_h}:force_original_aspect_ratio=increase,"
                f"crop={layer_w}:{layer_h},fps=30,format=yuva420p"
            )
            if opacity < 0.99:
                chain += f",colorchannelmixer=aa={opacity:.2f}"
            td = min(float(c.get("transition_duration", 0.35)), dur * 0.4)
            tr = c.get("transition", "none")
            if td > 0.05 and tr in {"fade-in", "fade-in-out"}:
                chain += f",fade=t=in:st=0:d={td:.3f}:alpha=1"
            if td > 0.05 and tr in {"fade-out", "fade-in-out"}:
                chain += f",fade=t=out:st={max(0.0, dur - td):.3f}:d={td:.3f}:alpha=1"
            if td > 0.05 and tr == "zoom-in":
                chain += f",fade=t=in:st=0:d={td:.3f}:alpha=1"
            chain += f",setpts=PTS-STARTPTS+{t_start:.3f}/TB[vl{i}]"
            v_filters.append(chain)

            # Build animated overlay X/Y expression (keyframe or slide transition)
            if not is_overlay and not kf_enabled and tr not in {"slide-left", "slide-up"}:
                ox_expr, oy_expr = "0", "0"
            elif kf_enabled:
                ex = float(c.get("kf_end_x", pos_x))
                ey = float(c.get("kf_end_y", pos_y))
                ox_expr = f"W*({pos_x:.3f}+({ex - pos_x:.3f})*min(1,max(0,(t-{t_start:.3f})/{dur:.3f})))"
                oy_expr = f"H*({pos_y:.3f}+({ey - pos_y:.3f})*min(1,max(0,(t-{t_start:.3f})/{dur:.3f})))"
            elif tr == "slide-left" and td > 0.05:
                ox_expr = f"W*({pos_x:.3f}+(1-{pos_x:.3f})*max(0,1-(t-{t_start:.3f})/{td:.3f}))"
                oy_expr = f"H*{pos_y:.3f}"
            elif tr == "slide-up" and td > 0.05:
                ox_expr = f"W*{pos_x:.3f}"
                oy_expr = f"H*({pos_y:.3f}+(1-{pos_y:.3f})*max(0,1-(t-{t_start:.3f})/{td:.3f}))"
            else:
                ox_expr = f"W*{pos_x:.3f}"
                oy_expr = f"H*{pos_y:.3f}"

            v_next = f"vb{i}"
            v_filters.append(f"[{v_curr}][vl{i}]overlay=x='{ox_expr}':y='{oy_expr}':enable='between(t,{t_start:.3f},{t_end:.3f})'[{v_next}]")
            v_curr = v_next

            # Include audio from video clip if present and volume > 0
            if asset.get("kind") == "video" and asset.get("has_audio") and float(c.get("volume", 1.0)) > 0:
                delay_ms = int(round(t_start * 1000))
                vol = float(c.get("volume", 1.0))
                af = f"[{input_idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={vol:.2f}"
                if float(c.get("fade_in", 0.0)) > 0.05:
                    af += f",afade=t=in:st=0:d={min(dur * 0.5, float(c['fade_in'])):.3f}"
                if float(c.get("fade_out", 0.0)) > 0.05:
                    fd = min(dur * 0.5, float(c["fade_out"]))
                    af += f",afade=t=out:st={max(0.0, dur - fd):.3f}:d={fd:.3f}"
                af += f",adelay={delay_ms}|{delay_ms}[va{i}]"
                a_filters.append(af)
                a_inputs.append(f"[va{i}]")

            input_idx += 1

        # Audio-only tracks (A1-A3)
        for j, c in enumerate(a_clips):
            asset = assets_map.get(c["asset_id"])
            if not asset:
                continue
            src = (assets_dir / asset["filename"]).resolve()
            if assets_dir.resolve() not in src.parents:
                continue
            dur = max(0.2, float(c["duration"]))
            t_start = max(0.0, float(c["timeline_start"]))
            s_start = max(0.0, float(c.get("source_start", 0.0)))
            delay_ms = int(round(t_start * 1000))
            vol = float(c.get("volume", 1.0))

            inputs.extend(["-ss", f"{s_start:.3f}", "-t", f"{dur:.3f}", "-i", str(src)])
            af = f"[{input_idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={vol:.2f}"
            if float(c.get("fade_in", 0.0)) > 0.05:
                af += f",afade=t=in:st=0:d={min(dur * 0.5, float(c['fade_in'])):.3f}"
            if float(c.get("fade_out", 0.0)) > 0.05:
                fd = min(dur * 0.5, float(c["fade_out"]))
                af += f",afade=t=out:st={max(0.0, dur - fd):.3f}:d={fd:.3f}"
            af += f",adelay={delay_ms}|{delay_ms}[at{j}]"
            a_filters.append(af)
            a_inputs.append(f"[at{j}]")
            input_idx += 1

        # Text / subtitle overlays (T1 bottom caption, T2 centered title)
        # Route Tamil clips through libass (HarfBuzz-ng) so split matras & conjuncts shape properly.
        t_clips = [c for c in clips if c["track"] in TEXT_TRACKS and (c.get("text") or "").strip()]
        tamil_clips = [c for c in t_clips if _has_tamil(c["text"])]
        ascii_clips = [c for c in t_clips if not _has_tamil(c["text"])]
        for k, c in enumerate(ascii_clips):
            txt_file = txt_dir / f"t{k}.txt"
            txt_file.write_text(c["text"].strip(), encoding="utf-8")
            esc = _escape_drawtext_path(txt_file)
            font_opt = _resolve_fontfile(c["text"])
            t_start = max(0.0, float(c["timeline_start"]))
            t_end = t_start + max(0.2, float(c["duration"]))
            fsize = int(c.get("font_size", 42 if c["track"] == "T2" else 30))
            color = c.get("color", "#ffffff")
            y_expr = "h-th-54" if c["track"] == "T1" else "(h-th)/2"
            v_next = f"vt{k}"
            v_filters.append(
                f"[{v_curr}]drawtext={font_opt}textfile='{esc}':fontsize={fsize}:fontcolor={color}:"
                f"box=1:boxcolor=black@0.55:boxborderw=14:x=(w-tw)/2:y={y_expr}:"
                f"enable='between(t,{t_start:.3f},{t_end:.3f})'[{v_next}]"
            )
            v_curr = v_next
        if tamil_clips:
            ass_file = txt_dir / "tamil_captions.ass"
            _write_tamil_ass(ass_file, tamil_clips, out_w, out_h)
            ass_esc = _escape_drawtext_path(ass_file)
            v_next = "vt_tamil"
            font_dir = os.environ.get("FRAMELAB_FONT_DIR")
            font_option = f":fontsdir='{_escape_drawtext_path(Path(font_dir))}'" if font_dir and Path(font_dir).is_dir() else ""
            v_filters.append(f"[{v_curr}]ass='{ass_esc}'{font_option}[{v_next}]")
            v_curr = v_next

        # Ensure output always has a valid stereo audio stream
        if a_inputs:
            a_filters.append(
                "".join(a_inputs) + f"amix=inputs={len(a_inputs)}:normalize=0:dropout_transition=0,"
                f"apad=whole_dur={total_dur:.3f},atrim=0:{total_dur:.3f}[aout]"
            )
        else:
            inputs.extend(["-f", "lavfi", "-t", f"{total_dur:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"])
            a_filters.append(f"[{input_idx}:a]atrim=0:{total_dur:.3f}[aout]")

        fc = ";".join(v_filters + a_filters)
        final_mp4 = out_dir / "export.mp4"
        cmd = [
            "ffmpeg", "-y", "-v", "error",
            *inputs,
            "-filter_complex", fc,
            "-map", f"[{v_curr}]",
            "-map", "[aout]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
            "-movflags", "+faststart",
            "-t", f"{total_dur:.3f}",
            str(final_mp4),
        ]
        _set_export(project_id, progress=45, stage="Rendering multi-track video with FFmpeg")
        _log_export(project_id, f"Compositing {len(v_clips)} visual, {len(a_clips)} audio, {len(t_clips)} text clip(s) -> {out_w}x{out_h}, {total_dur:.2f}s")
        proc = subprocess.run(cmd, capture_output=True, text=True)
        shutil.rmtree(txt_dir, ignore_errors=True)
        if proc.returncode != 0 or not final_mp4.exists():
            raise RuntimeError(f"FFmpeg multi-track export failed: {(proc.stderr or '')[-600:]}")

        meta = _probe_asset(final_mp4, "video")
        output_info = {
            "filename": f"framelab-{project_id}.mp4",
            "duration": meta["duration"],
            "width": meta["width"],
            "height": meta["height"],
            "size_bytes": final_mp4.stat().st_size,
            "preview_url": f"/api/projects/{project_id}/export/preview",
            "download_url": f"/api/projects/{project_id}/export/download",
        }
        _log_export(project_id, f"Export complete: {output_info['width']}x{output_info['height']}, {output_info['duration']}s")
        _set_export(project_id, status="completed", progress=100, stage="Export complete", output=output_info, error=None)
    except Exception as exc:
        _log_export(project_id, f"Error: {exc}")
        _set_export(project_id, status="failed", stage="Export failed", error=str(exc))


def VIDEO_TRACKS_ORDER(track: str) -> int:
    return {"V1": 1, "V2": 2, "V3": 3}.get(track, 9)


def get_export_file(project_id: str) -> Path | None:
    pdir = _safe_project_dir(project_id)
    out = (pdir / "out" / "export.mp4").resolve()
    if pdir not in out.parents or not out.exists():
        return None
    return out

