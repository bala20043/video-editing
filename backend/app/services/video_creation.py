"""AI Video Creation service backed by Motion Educator, Edge TTS, and FFmpeg.

Every job runs inside an isolated folder under:
    workspace/motion-educator/generated/<job_id>/

Original examples (how-gps-works, how-gps-works-tamil) and the shared
Motion Educator engine (kit/) are never modified.
"""

from __future__ import annotations

import asyncio
import html
import importlib.util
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

import httpx

from app.data_paths import motion_engine_root, motion_workspace_root

# Project directories (resolved from backend/app/services/video_creation.py)
REPO_ROOT = Path(__file__).resolve().parents[3]
MOTION_ROOT = motion_engine_root(REPO_ROOT)
MOTION_WORKSPACE_ROOT = motion_workspace_root(MOTION_ROOT)
GENERATED_ROOT = MOTION_WORKSPACE_ROOT / "generated"
TEMPLATES_CATALOG = MOTION_ROOT / "templates" / "catalog.json"
RENDER_SCRIPT = MOTION_ROOT / "kit" / "tools" / "render.mjs"
ENGINE_SCRIPT = MOTION_ROOT / "kit" / "engine" / "motion.js"
MUSIC_TRACK = MOTION_ROOT / "kit" / "audio" / "lib" / "music" / "xceed_thru_johann.mp3"

JOB_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{4,48}$")

ASPECT_RATIOS: dict[str, dict[str, Any]] = {
    "16:9": {"label": "Landscape (16:9)", "width": 1920, "height": 1080, "format": "1920x1080"},
    "9:16": {"label": "Vertical Reel (9:16)", "width": 1080, "height": 1920, "format": "1080x1920"},
    "1:1": {"label": "Square (1:1)", "width": 1080, "height": 1080, "format": "1080x1080"},
}

VOICES: list[dict[str, str]] = [
    {
        "id": "en-US-AriaNeural",
        "label": "Aria (English US · Female)",
        "language": "en",
        "gender": "Female",
        "locale": "en-US",
        "provider": "edge-tts",
    },
    {
        "id": "en-US-GuyNeural",
        "label": "Guy (English US · Male)",
        "language": "en",
        "gender": "Male",
        "locale": "en-US",
        "provider": "edge-tts",
    },
    {
        "id": "en-IN-NeerjaNeural",
        "label": "Neerja (English India · Female)",
        "language": "en",
        "gender": "Female",
        "locale": "en-IN",
        "provider": "edge-tts",
    },
    {
        "id": "ta-IN-PallaviNeural",
        "label": "Pallavi (Tamil India · Female)",
        "language": "ta",
        "gender": "Female",
        "locale": "ta-IN",
        "provider": "edge-tts",
    },
    {
        "id": "ta-IN-ValluvarNeural",
        "label": "Valluvar (Tamil India · Male)",
        "language": "ta",
        "gender": "Male",
        "locale": "ta-IN",
        "provider": "edge-tts",
    },
]

VOICE_BY_ID = {v["id"]: v for v in VOICES}

LANGUAGES = [
    {"id": "en", "label": "English"},
    {"id": "ta", "label": "Tamil (தமிழ்)"},
]

TEMPLATE_ACCENTS = {
    "glass": "#b5f36d",
    "cosmos": "#38e1ff",
    "cutaway": "#ffb547",
    "micro": "#6ee7b7",
    "stickman": "#fbbf24",
    "clay": "#f97316",
    "isometric": "#60a5fa",
    "pixel": "#a78bfa",
    "blueprint": "#38bdf8",
    "chalkboard": "#facc15",
    "neon": "#22d3ee",
    "paper": "#fb923c",
    "whiteboard": "#4ade80",
    "watercolour": "#f472b6",
    "comic": "#fde047",
    "lowpoly": "#2dd4bf",
}

ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_VIDEO_EXTS = {".mp4", ".mov", ".webm"}
ALLOWED_MEDIA_EXTS = ALLOWED_IMAGE_EXTS | ALLOWED_VIDEO_EXTS
MAX_MEDIA_BYTES = 100 * 1024 * 1024        # 100 MB per file
MAX_TOTAL_MEDIA_BYTES = 150 * 1024 * 1024  # 150 MB total per job
MAX_MEDIA_FILES = 10

_jobs_lock = threading.Lock()
_jobs: dict[str, dict[str, Any]] = {}
_job_queue: queue.Queue[str] = queue.Queue()
_pending_order: list[str] = []
_worker_lock = threading.Lock()
_worker_started = False


def _ensure_worker() -> None:
    """Start the single sequential background worker thread (concurrency = 1)."""
    global _worker_started
    with _worker_lock:
        if _worker_started:
            return
        t = threading.Thread(target=_queue_worker, daemon=True, name="framelab-video-worker")
        t.start()
        _worker_started = True


def _queue_worker() -> None:
    while True:
        job_id = _job_queue.get()
        try:
            with _jobs_lock:
                if job_id in _pending_order:
                    _pending_order.remove(job_id)
                _refresh_queue_positions_locked()
            _run_pipeline(job_id)
        finally:
            _job_queue.task_done()


def _refresh_queue_positions_locked() -> None:
    for idx, pending_id in enumerate(_pending_order, start=1):
        job = _jobs.get(pending_id)
        if job and job.get("status") == "queued":
            job["queue_position"] = idx
            job["stage"] = f"Queued (position {idx})"
            _save_job(job)


def detect_ai_provider() -> str | None:
    """Detect a configured LLM provider from environment variables (never hardcoded)."""
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        return "gemini"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai"
    return None


def check_engine_health() -> dict[str, Any]:
    """Verify Motion Educator files, Node deps, Chromium/Playwright, FFmpeg, and Edge TTS."""
    motion_modules = Path(os.environ.get("FRAMELAB_MOTION_MODULES_DIR") or MOTION_ROOT / "node_modules")
    checks = {
        "motion_educator_dir": MOTION_ROOT.exists(),
        "render_script": RENDER_SCRIPT.exists(),
        "engine_script": ENGINE_SCRIPT.exists(),
        "templates_catalog": TEMPLATES_CATALOG.exists(),
        "node_playwright": (motion_modules / "playwright").exists(),
        "node_gsap": (motion_modules / "gsap").exists(),
        "node_three": (motion_modules / "three").exists(),
        "node_cli": bool(os.environ.get("FRAMELAB_NODE_PATH") and Path(os.environ["FRAMELAB_NODE_PATH"]).is_file()) or shutil.which("node") is not None,
        "ffmpeg_cli": bool(os.environ.get("FRAMELAB_FFMPEG_PATH") and Path(os.environ["FRAMELAB_FFMPEG_PATH"]).is_file()) or shutil.which("ffmpeg") is not None,
        "ffprobe_cli": bool(os.environ.get("FRAMELAB_FFPROBE_PATH") and Path(os.environ["FRAMELAB_FFPROBE_PATH"]).is_file()) or shutil.which("ffprobe") is not None,
        "edge_tts": importlib.util.find_spec("edge_tts") is not None,
    }
    missing = [name for name, ok in checks.items() if not ok]
    available = len(missing) == 0
    if available:
        message = "Motion Educator, Node.js, Playwright, FFmpeg, and Edge TTS are ready."
    else:
        message = f"Missing required components: {', '.join(missing)}. See README.md for setup instructions."
    return {
        "available": available,
        "checks": checks,
        "missing": missing,
        "message": message,
        "music_available": MUSIC_TRACK.exists(),
    }


def load_templates() -> list[dict[str, Any]]:
    if not TEMPLATES_CATALOG.exists():
        return []
    data = json.loads(TEMPLATES_CATALOG.read_text(encoding="utf-8"))
    items = []
    for t in data.get("templates", []):
        key = t.get("key", "")
        if not key:
            continue
        if (MOTION_ROOT / "templates" / key / "template.json").exists():
            items.append({
                "key": key,
                "name": t.get("name", key.title()),
                "medium": t.get("medium", "Motion graphics"),
                "mode": t.get("mode", ""),
                "status": t.get("status", "concept"),
                "accent": TEMPLATE_ACCENTS.get(key, "#b5f36d"),
            })
    items.sort(key=lambda x: (0 if x["status"] == "ready" else 1, x["name"]))
    return items


def get_options() -> dict[str, Any]:
    ai_provider = detect_ai_provider()
    health = check_engine_health()
    return {
        "engine": "motion-educator",
        "engine_available": health["available"],
        "engine_health": health,
        "music_available": health["music_available"],
        "max_concurrent_jobs": 1,
        "max_media_files": MAX_MEDIA_FILES,
        "max_file_bytes": MAX_MEDIA_BYTES,
        "max_total_media_bytes": MAX_TOTAL_MEDIA_BYTES,
        "ai_script_provider": ai_provider,
        "ai_script_configured": ai_provider is not None,
        "aspect_ratios": [{"id": k, **v} for k, v in ASPECT_RATIOS.items()],
        "languages": LANGUAGES,
        "voices": VOICES,
        "templates": load_templates(),
        "allowed_media_extensions": sorted(ALLOWED_MEDIA_EXTS),
    }


def draft_script_from_topic(topic: str, language: str = "en", target_duration_sec: int = 30) -> dict[str, Any]:
    """Generate a real narration script from a topic using a configured LLM provider.

    Never fabricates or fakes AI output when no API key is configured.
    """
    topic = (topic or "").strip()
    if not topic:
        raise ValueError("Video topic is required.")
    if language not in {"en", "ta"}:
        raise ValueError("Unsupported language. Use 'en' or 'ta'.")
    if not 15 <= int(target_duration_sec) <= 600:
        raise ValueError("Target duration must be between 15 and 600 seconds.")
    target_duration_sec = int(target_duration_sec)
    word_target = max(20, int(round(target_duration_sec * 2.2)))

    provider = detect_ai_provider()
    if not provider:
        raise RuntimeError(
            "No AI script provider is configured. Set GEMINI_API_KEY (or GOOGLE_API_KEY) "
            "or OPENAI_API_KEY in the backend environment, or enter your narration script manually."
        )

    lang_name = "Tamil (in Tamil script, natural spoken educational tone)" if language == "ta" else "English"
    max_output_tokens = max(900, min(8192, int(round(word_target * 2.2))))
    system_prompt = (
        "You are an educational video scriptwriter. Return ONLY the plain spoken narration script "
        "with no markdown, no headings, no stage directions, and no speaker labels."
    )
    user_prompt = (
        f"Write a clear, engaging narration script in {lang_name} explaining: {topic}\n"
        f"Target length: approximately {word_target} words ({target_duration_sec} seconds spoken). "
        "Use short, crisp sentences suitable for voiceover."
    )

    if provider == "gemini":
        api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {
            "contents": [{"parts": [{"text": f"{system_prompt}\n\n{user_prompt}"}]}],
            "generationConfig": {"temperature": 0.6, "maxOutputTokens": max_output_tokens},
        }
        with httpx.Client(timeout=45.0) as client:
            resp = client.post(url, params={"key": api_key}, json=payload)
        if resp.status_code >= 400:
            raise RuntimeError(f"Gemini script generation failed (HTTP {resp.status_code}).")
        data = resp.json()
        candidates = data.get("candidates") or []
        parts = (((candidates[0].get("content") or {}).get("parts")) or []) if candidates else []
        script = "".join(p.get("text", "") for p in parts).strip()
    else:
        api_key = os.environ.get("OPENAI_API_KEY")
        model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
        url = "https://api.openai.com/v1/chat/completions"
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.6,
            "max_tokens": max_output_tokens,
        }
        headers = {"Authorization": f"Bearer {api_key}"}
        with httpx.Client(timeout=45.0) as client:
            resp = client.post(url, headers=headers, json=payload)
        if resp.status_code >= 400:
            raise RuntimeError(f"OpenAI script generation failed (HTTP {resp.status_code}).")
        data = resp.json()
        choices = data.get("choices") or []
        script = ((choices[0].get("message") or {}).get("content", "") if choices else "").strip()

    if not script:
        raise RuntimeError(f"{provider.title()} returned an empty script.")

    return {
        "provider": provider,
        "language": language,
        "topic": topic,
        "script": script,
        "word_count": len(script.split()),
    }


def _safe_job_dir(job_id: str) -> Path:
    if not JOB_ID_RE.match(job_id):
        raise ValueError("Invalid job ID")
    GENERATED_ROOT.mkdir(parents=True, exist_ok=True)
    job_dir = (GENERATED_ROOT / job_id).resolve()
    if GENERATED_ROOT.resolve() not in job_dir.parents:
        raise ValueError("Job path escapes generated directory")
    return job_dir


def allocate_job_id() -> tuple[str, Path]:
    job_id = f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    job_dir = _safe_job_dir(job_id)
    job_dir.mkdir(parents=True, exist_ok=True)
    return job_id, job_dir


def _save_job(job: dict[str, Any]) -> None:
    job_dir = _safe_job_dir(job["job_id"])
    job_dir.mkdir(parents=True, exist_ok=True)
    job["updated_at"] = datetime.now(timezone.utc).isoformat()
    (job_dir / "job.json").write_text(json.dumps(job, indent=2, ensure_ascii=False), encoding="utf-8")


def _update_job(job_id: str, **updates: Any) -> dict[str, Any]:
    with _jobs_lock:
        job = _jobs[job_id]
        job.update(updates)
        _save_job(job)
        return dict(job)


def _append_log(job_id: str, line: str) -> None:
    cleaned = line.strip()
    if not cleaned:
        return
    with _jobs_lock:
        job = _jobs[job_id]
        logs = job.setdefault("logs", [])
        logs.append(cleaned)
        if len(logs) > 50:
            del logs[:-50]
        _save_job(job)


def _mark_stale_if_interrupted(job: dict[str, Any]) -> dict[str, Any]:
    """Mark jobs left in running/queued across a server restart as failed cleanly."""
    if job.get("status") in {"queued", "running"} and job["job_id"] not in _jobs:
        job["status"] = "failed"
        job["stage"] = "Interrupted"
        job["queue_position"] = None
        job["error"] = "Job was interrupted before completion (server restarted). Please re-run."
        try:
            _save_job(job)
        except Exception:
            pass
    return job


def get_job(job_id: str) -> dict[str, Any] | None:
    job_dir = _safe_job_dir(job_id)
    with _jobs_lock:
        if job_id in _jobs:
            return dict(_jobs[job_id])
    meta_file = job_dir / "job.json"
    if meta_file.exists():
        data = json.loads(meta_file.read_text(encoding="utf-8"))
        data = _mark_stale_if_interrupted(data)
        with _jobs_lock:
            _jobs[job_id] = data
        return dict(data)
    return None


def list_jobs(limit: int = 20) -> list[dict[str, Any]]:
    GENERATED_ROOT.mkdir(parents=True, exist_ok=True)
    found: list[dict[str, Any]] = []
    for child in GENERATED_ROOT.iterdir():
        if not child.is_dir():
            continue
        meta = child / "job.json"
        if not meta.exists():
            continue
        try:
            with _jobs_lock:
                in_mem = _jobs.get(child.name)
            if in_mem is not None:
                data = dict(in_mem)
            else:
                data = _mark_stale_if_interrupted(json.loads(meta.read_text(encoding="utf-8")))
            found.append(data)
        except Exception:
            continue
    found.sort(key=lambda j: j.get("created_at", ""), reverse=True)
    return found[:limit]


def get_output_file(job_id: str) -> Path | None:
    job = get_job(job_id)
    if not job or job.get("status") != "completed":
        return None
    job_dir = _safe_job_dir(job_id)
    out_file = (job_dir / "out" / "final.mp4").resolve()
    if job_dir not in out_file.parents or not out_file.exists():
        return None
    return out_file


def _split_script_into_scenes(script: str, topic: str, total_dur: float) -> list[dict[str, Any]]:
    """Split a narration script into clean timed scenes proportional to word count."""
    cleaned = re.sub(r"\s+", " ", script).strip()
    if not cleaned:
        cleaned = topic.strip()

    raw_sentences = [s.strip() for s in re.split(r"(?<=[.!?।])\s+", cleaned) if s.strip()]
    if not raw_sentences:
        raw_sentences = [cleaned]

    scenes_text: list[str] = []
    for s in raw_sentences:
        if scenes_text and len(scenes_text[-1].split()) < 6 and len(raw_sentences) > 4:
            scenes_text[-1] = f"{scenes_text[-1]} {s}"
        else:
            scenes_text.append(s)

    if len(scenes_text) > 8:
        merged: list[str] = []
        chunk = max(1, (len(scenes_text) + 7) // 8)
        for i in range(0, len(scenes_text), chunk):
            merged.append(" ".join(scenes_text[i:i + chunk]))
        scenes_text = merged

    weights = [max(2, len(txt.split())) for txt in scenes_text]
    total_weight = sum(weights)

    cursor = 0.0
    scenes: list[dict[str, Any]] = []
    for i, (txt, w) in enumerate(zip(scenes_text, weights)):
        dur = total_dur * (w / total_weight) if i < len(scenes_text) - 1 else max(0.8, total_dur - cursor)
        end = min(total_dur, round(cursor + dur, 3))
        if i == len(scenes_text) - 1:
            end = round(total_dur, 3)
        scenes.append({
            "id": f"s{i + 1:02d}",
            "text": txt,
            "start": round(cursor, 3),
            "end": end,
        })
        cursor = end
    return scenes


def _probe_media(path: Path) -> dict[str, Any]:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration,size",
            "-show_entries", "stream=codec_type,codec_name,width,height,r_frame_rate",
            "-of", "json",
            str(path),
        ],
        text=True,
        stderr=subprocess.DEVNULL,
    )
    return json.loads(out)


def _probe_duration(path: Path) -> float:
    data = _probe_media(path)
    return float(data.get("format", {}).get("duration", 0.0))


def _extract_video_frames(video_path: Path, media_dir: Path, stem: str, count: int = 2) -> list[str]:
    """Extract representative PNG frames from an uploaded video using FFmpeg."""
    try:
        meta = _probe_media(video_path)
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"Uploaded video '{video_path.name}' could not be read by ffprobe.") from exc

    has_video = any(s.get("codec_type") == "video" for s in meta.get("streams", []))
    if not has_video:
        raise ValueError(f"Uploaded file '{video_path.name}' does not contain a video stream.")

    dur = float(meta.get("format", {}).get("duration", 0.0) or 0.0)
    timestamps = [0.0] if dur <= 0.5 else ([dur * 0.25] if count == 1 else [dur * 0.2, dur * 0.65])
    extracted: list[str] = []

    for idx, ts in enumerate(timestamps, start=1):
        out_name = f"{stem}-frame-{idx}.png"
        out_path = media_dir / out_name
        cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-ss", f"{max(0.0, ts):.3f}",
            "-i", str(video_path),
            "-frames:v", "1",
            str(out_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode == 0 and out_path.exists() and out_path.stat().st_size > 0:
            extracted.append(out_name)

    if not extracted:
        raise ValueError(f"Could not extract any preview frame from uploaded video '{video_path.name}'.")
    return extracted


def _generate_narration(script_text: str, voice_id: str, out_mp3: Path) -> float:
    partial_mp3 = out_mp3.with_name(f"{out_mp3.stem}.partial{out_mp3.suffix}")
    partial_mp3.unlink(missing_ok=True)
    out_mp3.unlink(missing_ok=True)

    try:
        import edge_tts

        async def _run() -> None:
            communicate = edge_tts.Communicate(script_text, voice_id)
            await communicate.save(str(partial_mp3))

        asyncio.run(_run())
        if not partial_mp3.exists() or partial_mp3.stat().st_size == 0:
            raise RuntimeError("the service returned an empty audio file")
        duration = _probe_duration(partial_mp3)
        if duration <= 0:
            raise RuntimeError("the service returned audio with no readable duration")
        partial_mp3.replace(out_mp3)
        return duration
    except Exception as exc:
        partial_mp3.unlink(missing_ok=True)
        out_mp3.unlink(missing_ok=True)
        raise RuntimeError(
            f"Edge TTS could not create valid narration for voice '{voice_id}'. "
            f"Check the internet connection and Edge TTS service, then retry. Details: {exc}"
        ) from exc


def _write_motion_project(
    job_dir: Path,
    *,
    topic: str,
    script: str,
    language: str,
    aspect_ratio: str,
    template: str,
    duration: float,
    include_text_overlays: bool,
    visual_media: list[str],
) -> dict[str, Any]:
    ar = ASPECT_RATIOS[aspect_ratio]
    width, height = ar["width"], ar["height"]
    accent = TEMPLATE_ACCENTS.get(template, "#b5f36d")
    scenes = _split_script_into_scenes(script, topic, duration)

    storyboard = {
        "title": topic[:90],
        "template": template,
        "standard": 3,
        "question": topic[:140],
        "audience": "FrameLab viewer",
        "promise": topic[:160],
        "language": language,
        "duration": round(duration, 3),
        "fps": 30,
        "format": ar["format"],
        "look": {"accent": accent, "mood": "Clean Motion Educator frame rendered by FrameLab."},
        "acts": [
            {"id": "main", "title": "Story", "goal": "Deliver the narrated script cleanly.", "rail": False},
        ],
        "shots": [
            {
                "id": sc["id"],
                "act": "main",
                "type": "motion",
                "start": sc["start"],
                "end": sc["end"],
                "caption": False,
                "voice": sc["text"],
                "teaches": sc["text"][:100],
                "frames": [
                    {"at": 0, "note": "Scene start", "draw": []},
                    {"at": 1, "note": "Scene end", "draw": []},
                ],
            }
            for sc in scenes
        ],
    }
    (job_dir / "storyboard.json").write_text(json.dumps(storyboard, indent=2, ensure_ascii=False), encoding="utf-8")

    # Whole-line animation ensures Tamil/Unicode ligatures never split or break
    is_tamil = language == "ta"
    font_family = '"Nirmala UI", "Latha", sans-serif' if is_tamil else '"Space Grotesk", "DM Sans", sans-serif'
    body_font = '"Nirmala UI", "Latha", sans-serif' if is_tamil else '"DM Sans", "Segoe UI", sans-serif'
    title_size = 58 if aspect_ratio == "16:9" else (48 if aspect_ratio == "1:1" else 46)
    line_size = 44 if aspect_ratio == "16:9" else (36 if aspect_ratio == "1:1" else 34)

    scene_sections = []
    total_scenes = len(scenes)
    for idx, sc in enumerate(scenes):
        sid = sc["id"]
        media_el = ""
        if visual_media:
            chosen = visual_media[idx % len(visual_media)]
            media_el = (
                f'<div class="media-frame">'
                f'<img class="media-img" src="media/{html.escape(chosen)}" alt="" />'
                f'</div>'
            )

        if include_text_overlays:
            badge_label = html.escape(topic[:60]) if idx == 0 else f"{idx + 1:02d} / {total_scenes:02d}"
            text_html = html.escape(sc["text"])
            if idx == 0:
                inner = (
                    f'<div class="scene-card hero-card">'
                    f'<div class="kicker-pill"><span class="k-dot"></span>{badge_label}</div>'
                    f'<h1 class="hero-title">{html.escape(topic)}</h1>'
                    f'<p class="hero-sub">{text_html}</p>'
                    f'</div>'
                )
            else:
                inner = (
                    f'<div class="scene-card">'
                    f'<div class="kicker-pill"><span class="k-dot"></span>{badge_label}</div>'
                    f'<p class="scene-copy">{text_html}</p>'
                    f'</div>'
                )
        else:
            inner = (
                f'<div class="visual-orb" aria-hidden="true">'
                f'<div class="orb-ring r1"></div>'
                f'<div class="orb-ring r2"></div>'
                f'<div class="orb-ring r3"></div>'
                f'<div class="orb-core"></div>'
                f'</div>'
            )

        scene_sections.append(
            f'<section class="scene fl-scene" id="{sid}" data-idx="{idx}">'
            f'{media_el}'
            f'{inner}'
            f'</section>'
        )

    index_html = f"""<!doctype html>
<html lang="{html.escape(language)}">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{html.escape(topic)}</title>
    <link rel="stylesheet" href="../../kit/css/film.css" />
    <link rel="stylesheet" href="film.css" />
    <script type="importmap">
      {{ "imports": {{ "three": "../../node_modules/three/build/three.module.min.js", "three/addons/": "../../node_modules/three/examples/jsm/" }} }}
    </script>
    <script src="../../node_modules/gsap/dist/gsap.min.js"></script>
  </head>
  <body>
    <div id="root">
      <canvas id="fl-bg" width="{width}" height="{height}"></canvas>
      {"".join(scene_sections)}
      <div id="fl-progress"><i></i></div>
    </div>
    <script type="module" src="film.js"></script>
  </body>
</html>
"""
    (job_dir / "index.html").write_text(index_html, encoding="utf-8")

    film_css = f"""
:root {{
  --accent: {accent};
  --fl-title: {font_family};
  --fl-body: {body_font};
}}
#fl-bg {{
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}}
.fl-scene {{
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: {70 if aspect_ratio != "9:16" else 90}px {80 if aspect_ratio == "16:9" else 60}px;
  gap: 32px;
  text-align: center;
}}
.media-frame {{
  position: absolute;
  inset: 0;
  overflow: hidden;
  z-index: 0;
}}
.media-img {{
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: brightness({"0.44" if include_text_overlays else "0.86"}) saturate(1.05);
  transform-origin: 50% 50%;
}}
.scene-card {{
  position: relative;
  z-index: 2;
  max-width: {1360 if aspect_ratio == "16:9" else 900}px;
  padding: {52 if aspect_ratio == "16:9" else 42}px {60 if aspect_ratio == "16:9" else 40}px;
  border-radius: 30px;
  background: rgba(12, 16, 14, 0.72);
  border: 1.5px solid color-mix(in srgb, var(--accent) 42%, rgba(255,255,255,0.16));
  box-shadow: 0 30px 90px rgba(0, 0, 0, 0.45), inset 0 1px 0 rgba(255, 255, 255, 0.14);
  backdrop-filter: blur(18px);
}}
.kicker-pill {{
  display: inline-flex;
  align-items: center;
  gap: 10px;
  padding: 10px 22px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.08);
  border: 1px solid color-mix(in srgb, var(--accent) 45%, rgba(255,255,255,0.18));
  color: var(--accent);
  font: 700 22px/1 var(--fl-body);
  letter-spacing: {"0" if is_tamil else "0.08em"};
  text-transform: {"none" if is_tamil else "uppercase"};
  margin-bottom: 24px;
}}
.k-dot {{
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: var(--accent);
  box-shadow: 0 0 14px var(--accent);
}}
.hero-title {{
  margin: 0 0 22px;
  color: #f6f8f5;
  font: 700 {title_size}px/1.25 var(--fl-title);
  letter-spacing: {"0" if is_tamil else "-0.02em"};
  text-shadow: 0 4px 28px rgba(0, 0, 0, 0.45);
}}
.hero-sub,
.scene-copy {{
  margin: 0;
  color: #e4ebe3;
  font: 500 {line_size if aspect_ratio == "16:9" else line_size - 2}px/1.48 var(--fl-body);
  letter-spacing: {"0" if is_tamil else "-0.01em"};
}}
.visual-orb {{
  position: relative;
  z-index: 2;
  width: 460px;
  height: 460px;
  display: grid;
  place-items: center;
}}
.orb-ring {{
  position: absolute;
  border-radius: 50%;
  border: 2.5px solid color-mix(in srgb, var(--accent) 70%, white);
  box-shadow: 0 0 36px color-mix(in srgb, var(--accent) 32%, transparent);
}}
.orb-ring.r1 {{ width: 220px; height: 220px; opacity: 0.9; }}
.orb-ring.r2 {{ width: 340px; height: 340px; opacity: 0.55; border-style: dashed; }}
.orb-ring.r3 {{ width: 450px; height: 450px; opacity: 0.28; }}
.orb-core {{
  width: 96px;
  height: 96px;
  border-radius: 50%;
  background: radial-gradient(circle at 35% 35%, #ffffff, var(--accent) 58%, transparent 100%);
  box-shadow: 0 0 60px var(--accent), 0 0 120px color-mix(in srgb, var(--accent) 45%, transparent);
}}
#fl-progress {{
  position: absolute;
  left: 64px;
  right: 64px;
  bottom: 42px;
  height: 6px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.14);
  overflow: hidden;
  z-index: 6;
}}
#fl-progress i {{
  display: block;
  width: 0%;
  height: 100%;
  background: var(--accent);
  box-shadow: 0 0 16px var(--accent);
}}
"""
    (job_dir / "film.css").write_text(film_css, encoding="utf-8")

    film_js = f"""
import {{ createFilm }} from "../../kit/engine/motion.js";

const storyboard = await (await fetch("storyboard.json")).json();
const film = await createFilm({{ storyboard }});
const {{ tl, gsap, $, stage }} = film;
const D = storyboard.duration;
const W = {width};
const H = {height};
const ACCENT = "{accent}";

const bg = $("#fl-bg");
const ctx = bg.getContext("2d");
let seed = 42;
const rand = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 4294967296);
const dots = Array.from({{ length: 68 }}, () => ({{
  x: rand() * W,
  y: rand() * H,
  r: 1.5 + rand() * 3.8,
  vx: (rand() - 0.5) * 18,
  vy: (rand() - 0.5) * 14,
  a: 0.16 + rand() * 0.42,
}}));

film.each((t) => {{
  ctx.clearRect(0, 0, W, H);
  ctx.save();
  ctx.translate(W / 2, H / 2);
  ctx.rotate(t * 0.08);
  ctx.strokeStyle = ACCENT + "24";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.arc(0, 0, Math.min(W, H) * 0.36, 0, Math.PI * 2);
  ctx.stroke();
  ctx.setLineDash([12, 18]);
  ctx.beginPath();
  ctx.arc(0, 0, Math.min(W, H) * 0.46, 0, Math.PI * 2);
  ctx.stroke();
  ctx.restore();

  for (const d of dots) {{
    const x = ((d.x + d.vx * t) % W + W) % W;
    const y = ((d.y + d.vy * t) % H + H) % H;
    ctx.fillStyle = `rgba(255, 255, 255, ${{(d.a * (0.7 + 0.3 * Math.sin(t * 1.4 + d.r))).toFixed(3)}})`;
    ctx.beginPath();
    ctx.arc(x, y, d.r, 0, Math.PI * 2);
    ctx.fill();
  }}
}});

tl.to($("#fl-progress i"), {{ width: "100%", duration: D, ease: "none" }}, 0);

const shotList = storyboard.shots;
shotList.forEach((sc, idx) => {{
  const sel = "#" + sc.id;
  const dur = Math.max(0.5, sc.end - sc.start);
  film.scene(sel, sc.start, sc.end, {{ fadeIn: idx === 0 ? 0 : 0.35, fadeOut: idx === shotList.length - 1 ? 0.35 : 0.3 }});

  const card = $(sel + " .scene-card");
  if (card) {{
    gsap.set(card, {{ opacity: 0, y: 34, scale: 0.96 }});
    tl.to(card, {{ opacity: 1, y: 0, scale: 1, duration: Math.min(0.65, dur * 0.25), ease: "power3.out" }}, sc.start + 0.05);
    if (idx < shotList.length - 1) {{
      tl.to(card, {{ opacity: 0, y: -22, scale: 0.98, duration: Math.min(0.4, dur * 0.18), ease: "power2.in" }}, sc.end - 0.35);
    }}
  }}

  const orb = $(sel + " .visual-orb");
  if (orb) {{
    tl.fromTo($(sel + " .orb-core"), {{ scale: 0.88 }}, {{ scale: 1.14, duration: dur, ease: "sine.inOut", immediateRender: false }}, sc.start);
    tl.fromTo($(sel + " .orb-ring.r1"), {{ scale: 0.92, rotation: 0 }}, {{ scale: 1.08, rotation: 90, duration: dur, ease: "none", immediateRender: false }}, sc.start);
    tl.fromTo($(sel + " .orb-ring.r2"), {{ scale: 1.05, rotation: 0 }}, {{ scale: 0.94, rotation: -120, duration: dur, ease: "none", immediateRender: false }}, sc.start);
    tl.fromTo($(sel + " .orb-ring.r3"), {{ scale: 0.9, rotation: 0 }}, {{ scale: 1.1, rotation: 60, duration: dur, ease: "none", immediateRender: false }}, sc.start);
  }}

  const img = $(sel + " .media-img");
  if (img) {{
    tl.fromTo(img, {{ scale: 1.04 }}, {{ scale: 1.13, duration: dur, ease: "none", immediateRender: false }}, sc.start);
  }}

  film.light({{ lx: idx % 2 === 0 ? 0.38 : 0.64, ly: idx % 2 === 0 ? 0.42 : 0.62, glow: 0.62 }}, sc.start, Math.min(1.2, dur * 0.5));
}});

film.finish();
"""
    (job_dir / "film.js").write_text(film_js, encoding="utf-8")
    return {"scenes": len(scenes), "width": width, "height": height}


def _run_render(job_id: str, job_dir: Path, total_duration: float) -> Path:
    out_dir = job_dir / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    total_frames_est = max(1, int(round(total_duration * 30)))

    cmd = [
        os.environ.get("FRAMELAB_NODE_PATH") or shutil.which("node") or "node",
        str(RENDER_SCRIPT),
        str(job_dir),
        "--dir",
        str(out_dir),
        "--fps",
        "30",
        "--jobs",
        "2",
    ]
    _append_log(job_id, f"Running Motion Educator render ({total_frames_est} est. frames at 30 fps)...")

    proc = subprocess.Popen(
        cmd,
        cwd=str(MOTION_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    frame_pat = re.compile(r"(\d+)\s+of\s+(\d+)\s+frames")
    assert proc.stdout is not None
    for line in proc.stdout:
        _append_log(job_id, line)
        m = frame_pat.search(line)
        if m:
            done, tot = int(m.group(1)), max(1, int(m.group(2)))
            pct = 45 + int(40 * (done / tot))
            _update_job(job_id, progress=min(85, pct), stage="Rendering animation frames")

    code = proc.wait()
    picture = out_dir / "picture.mp4"
    if code != 0 or not picture.exists():
        raise RuntimeError(f"Motion Educator render failed (exit code {code}).")
    return picture


def _mux_final_video(
    job_id: str,
    picture: Path,
    voice_mp3: Path,
    out_mp4: Path,
    target_dur: float,
    include_music: bool,
) -> None:
    if include_music and MUSIC_TRACK.exists():
        fade_out_start = max(0.0, target_dur - 2.0)
        filter_complex = (
            f"[1:a]aresample=48000,aformat=channel_layouts=stereo,"
            f"apad=whole_dur={target_dur:.3f},atrim=0:{target_dur:.3f},asplit=2[vo_main][vo_sc];"
            f"[2:a]aresample=48000,aformat=channel_layouts=stereo,"
            f"atrim=0:{target_dur:.3f},asetpts=PTS-STARTPTS,"
            f"volume=-16dB,afade=t=in:st=0:d=0.5,afade=t=out:st={fade_out_start:.3f}:d=2.0[mus_raw];"
            f"[mus_raw][vo_sc]sidechaincompress=threshold=0.03:ratio=4:attack=30:release=350:makeup=1[mus_duck];"
            f"[vo_main][mus_duck]amix=inputs=2:normalize=0:dropout_transition=0,"
            f"atrim=0:{target_dur:.3f},alimiter=limit=0.89:attack=5:release=50[aout]"
        )
        cmd = [
            "ffmpeg", "-y",
            "-i", str(picture),
            "-i", str(voice_mp3),
            "-ss", "0.679", "-stream_loop", "-1", "-i", str(MUSIC_TRACK),
            "-filter_complex", filter_complex,
            "-map", "0:v:0",
            "-map", "[aout]",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart",
            "-t", f"{target_dur:.3f}",
            str(out_mp4),
        ]
    else:
        cmd = [
            "ffmpeg", "-y",
            "-i", str(picture),
            "-i", str(voice_mp3),
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart",
            "-t", f"{target_dur:.3f}",
            str(out_mp4),
        ]

    _append_log(job_id, "Muxing video, narration, and audio with FFmpeg...")
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not out_mp4.exists():
        tail = (proc.stderr or "")[-600:]
        raise RuntimeError(f"FFmpeg muxing failed: {tail}")


def _run_pipeline(job_id: str) -> None:
    try:
        job = get_job(job_id)
        if not job:
            return
        job_dir = _safe_job_dir(job_id)
        params = job["params"]

        # Step 1: Narration via Edge TTS
        _update_job(job_id, status="running", queue_position=None, progress=15, stage="Generating narration audio")
        _append_log(job_id, f"Synthesizing narration with {params['voice']}...")
        voice_dir = job_dir / "voice"
        voice_dir.mkdir(parents=True, exist_ok=True)
        voice_mp3 = voice_dir / "narration.mp3"
        voice_dur = _generate_narration(params["script"], params["voice"], voice_mp3)
        total_dur = round(max(3.0, voice_dur + 0.8), 3)
        _append_log(job_id, f"Narration ready: {voice_dur:.2f}s (video duration {total_dur:.2f}s)")

        # Step 2: Prepare visual media (images directly + representative frames from videos)
        visual_media: list[str] = []
        media_dir = job_dir / "media"
        for mf in params.get("media_files", []):
            if mf["kind"] == "image":
                visual_media.append(mf["filename"])
            elif mf["kind"] == "video":
                _update_job(job_id, progress=25, stage="Extracting frames from uploaded video")
                video_path = (media_dir / mf["filename"]).resolve()
                stem = Path(mf["filename"]).stem
                frames = _extract_video_frames(video_path, media_dir, stem, count=2)
                visual_media.extend(frames)
                _append_log(job_id, f"Extracted {len(frames)} frame(s) from {mf['original_name']}")

        # Step 3: Build isolated Motion Educator project
        _update_job(job_id, progress=34, stage="Building storyboard and scenes")
        layout = _write_motion_project(
            job_dir,
            topic=params["topic"],
            script=params["script"],
            language=params["language"],
            aspect_ratio=params["aspect_ratio"],
            template=params["template"],
            duration=total_dur,
            include_text_overlays=params["include_text_overlays"],
            visual_media=visual_media,
        )
        _append_log(
            job_id,
            f"Prepared {layout['scenes']} scenes ({layout['width']}x{layout['height']}, "
            f"template={params['template']}, visuals={len(visual_media)})",
        )

        # Step 4: Render animation via Motion Educator
        _update_job(job_id, progress=45, stage="Rendering animation frames")
        picture_mp4 = _run_render(job_id, job_dir, total_dur)

        # Step 5: Mux final MP4 with narration + optional music
        _update_job(job_id, progress=90, stage="Mixing audio and exporting MP4")
        final_mp4 = job_dir / "out" / "final.mp4"
        _mux_final_video(
            job_id=job_id,
            picture=picture_mp4,
            voice_mp3=voice_mp3,
            out_mp4=final_mp4,
            target_dur=total_dur,
            include_music=params["include_music"],
        )

        # Step 6: Verify final MP4
        meta = _probe_media(final_mp4)
        v_stream = next((s for s in meta.get("streams", []) if s.get("codec_type") == "video"), {})
        output_info = {
            "filename": f"framelab-{job_id}.mp4",
            "duration": round(float(meta.get("format", {}).get("duration", total_dur)), 2),
            "size_bytes": int(meta.get("format", {}).get("size", final_mp4.stat().st_size)),
            "width": v_stream.get("width", layout["width"]),
            "height": v_stream.get("height", layout["height"]),
            "codec": v_stream.get("codec_name", "h264"),
            "requested_duration_sec": int(params.get("target_duration_sec", 30)),
            "duration_difference_sec": round(
                float(meta.get("format", {}).get("duration", total_dur)) - int(params.get("target_duration_sec", 30)), 2
            ),
            "visual_media_count": len(visual_media),
            "preview_url": f"/api/video-creation/jobs/{job_id}/preview",
            "download_url": f"/api/video-creation/jobs/{job_id}/download",
        }
        delta = output_info["duration_difference_sec"]
        _append_log(
            job_id,
            f"Completed: requested {output_info['requested_duration_sec']}s, rendered {output_info['duration']}s "
            f"(difference {delta:+.2f}s); narration was not time-stretched.",
        )
        _update_job(job_id, status="completed", queue_position=None, progress=100, stage="Completed", output=output_info, error=None)
    except Exception as exc:
        _append_log(job_id, f"Error: {exc}")
        _update_job(job_id, status="failed", queue_position=None, stage="Failed", error=str(exc))


def create_job(
    *,
    topic: str,
    script: str,
    aspect_ratio: str,
    language: str,
    voice: str,
    template: str,
    include_music: bool = True,
    include_text_overlays: bool = True,
    target_duration_sec: int = 30,
    media_files: list[dict[str, str]] | None = None,
    job_id: str | None = None,
    enqueue: bool = True,
) -> dict[str, Any]:
    topic = topic.strip()
    script = script.strip()
    if not topic:
        raise ValueError("Video topic is required.")
    if not script:
        raise ValueError("Narration script is required.")
    if len(script) > 20000:
        raise ValueError("Script must be 20000 characters or fewer.")
    if not isinstance(target_duration_sec, int) or isinstance(target_duration_sec, bool) or not 15 <= target_duration_sec <= 600:
        raise ValueError("Target duration must be between 15 and 600 seconds.")
    if aspect_ratio not in ASPECT_RATIOS:
        raise ValueError(f"Unsupported aspect ratio: {aspect_ratio}")
    if voice not in VOICE_BY_ID:
        raise ValueError(f"Unsupported voice: {voice}")
    if VOICE_BY_ID[voice]["language"] != language:
        raise ValueError(f"Voice '{voice}' does not match language '{language}'.")

    valid_templates = {t["key"] for t in load_templates()}
    if template not in valid_templates:
        raise ValueError(f"Unsupported template: {template}")

    health = check_engine_health()
    if not health["available"]:
        raise RuntimeError(health["message"])

    if job_id is None:
        job_id, _ = allocate_job_id()
    else:
        _safe_job_dir(job_id).mkdir(parents=True, exist_ok=True)

    job: dict[str, Any] = {
        "job_id": job_id,
        "status": "queued",
        "queue_position": 1,
        "progress": 5,
        "stage": "Queued",
        "error": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "params": {
            "topic": topic,
            "script": script,
            "aspect_ratio": aspect_ratio,
            "language": language,
            "voice": voice,
            "template": template,
            "include_music": bool(include_music),
            "include_text_overlays": bool(include_text_overlays),
            "target_duration_sec": target_duration_sec,
            "media_files": media_files or [],
        },
        "output": None,
        "logs": ["Job queued in sequential worker."],
    }

    with _jobs_lock:
        _jobs[job_id] = job
        _pending_order.append(job_id)
        job["queue_position"] = len(_pending_order)
        if len(_pending_order) > 1:
            job["stage"] = f"Queued (position {len(_pending_order)})"
        _save_job(job)

    if enqueue:
        _ensure_worker()
        _job_queue.put(job_id)

    return dict(job)
