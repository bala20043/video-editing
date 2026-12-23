"""Phase F: Safe, Idempotent Automatic Temporary-File Cleanup.

Safety invariants:
- ONLY allowlisted temporary render artifacts may be deleted.
- Permanent user/editable files (manifests, storyboard.json, index.html, film.css,
  film.js, media/*, voice/*.mp3, out/final.mp4, out/export.mp4, version snapshots)
  are NEVER deleted automatically — not even for abandoned jobs.
- Completed jobs are cleaned ONLY after ffprobe confirms out/final.mp4 exists,
  is non-empty, has a valid video stream, and has a positive duration.
- Failed, queued, running, and interrupted jobs preserve temporary files during
  the configurable FRAMELAB_TEMP_RETENTION_HOURS recovery window.
- Cloud cleanup is strictly limited to the private `temporary-renders` bucket
  and verifies authenticated user/project ownership before deleting any object.
- Repeated cleanup runs are idempotent.

Note on web architecture:
  Website video rendering will eventually require a dedicated cloud rendering
  worker (e.g. a containerized job runner with FFmpeg/Motion Educator/Playwright),
  NOT the user's local desktop process.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.services import supabase_client as sc
from app.services import video_creation as vc

logger = logging.getLogger("framelab.cleanup")

TEMP_BUCKET = "temporary-renders"
DEFAULT_RETENTION_HOURS = 24.0

# Exact relative paths inside a Motion Educator job folder that are permanent
PERMANENT_EXACT_NAMES = frozenset({
    "job.json",
    "storyboard.json",
    "index.html",
    "film.css",
    "film.js",
    "final.mp4",
    "export.mp4",
})
PERMANENT_DIRS = frozenset({"media", "versions", "editable_projects"})
TEMP_DIR_NAMES = frozenset({"frames", ".tmp", ".txt"})
TEMP_FILE_SUFFIXES = (".tmp", ".part", ".partial", ".temp.mp4", ".temp.wav")


def get_retention_hours(environ: dict[str, str] | None = None) -> float:
    env = os.environ if environ is None else environ
    raw = (env.get("FRAMELAB_TEMP_RETENTION_HOURS") or "").strip()
    if not raw:
        return DEFAULT_RETENTION_HOURS
    try:
        val = float(raw)
        return max(1.0, val)
    except ValueError:
        return DEFAULT_RETENTION_HOURS


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _is_permanent_path(job_dir: Path, candidate: Path) -> bool:
    rel = candidate.resolve().relative_to(job_dir.resolve())
    parts = rel.parts
    if not parts:
        return True
    if parts[0] in PERMANENT_DIRS:
        return True
    if parts[-1] in PERMANENT_EXACT_NAMES:
        return True
    # Preserve final narration audio tracks under voice/
    if parts[0] == "voice" and candidate.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg", ".flac"}:
        if not any(candidate.name.lower().endswith(suf) for suf in TEMP_FILE_SUFFIXES):
            return True
    return False


def _record_cleanup_log(root: Path, entry: dict[str, Any]) -> None:
    try:
        root.mkdir(parents=True, exist_ok=True)
        log_file = root / ".cleanup_log.jsonl"
        with log_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as exc:
        logger.warning("Failed to append cleanup audit log: %s", exc)


def verify_export_mp4(mp4_path: Path) -> dict[str, Any]:
    """Verify exported MP4 exists, is non-empty, has a valid video stream, and positive duration."""
    if not mp4_path.exists() or not mp4_path.is_file():
        return {"valid": False, "reason": "Final MP4 does not exist.", "size_bytes": 0, "duration": 0.0}
    size = mp4_path.stat().st_size
    if size <= 0:
        return {"valid": False, "reason": "Final MP4 is empty (0 bytes).", "size_bytes": 0, "duration": 0.0}

    ffprobe = os.environ.get("FRAMELAB_FFPROBE_PATH") or shutil.which("ffprobe") or "ffprobe"
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v", "error",
                "-show_entries", "format=duration,size",
                "-show_entries", "stream=codec_type,codec_name,width,height",
                "-of", "json",
                str(mp4_path),
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except Exception as exc:
        return {"valid": False, "reason": f"ffprobe execution failed: {exc}", "size_bytes": size, "duration": 0.0}

    if proc.returncode != 0:
        return {"valid": False, "reason": "ffprobe rejected final MP4.", "size_bytes": size, "duration": 0.0}

    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return {"valid": False, "reason": "ffprobe returned invalid JSON.", "size_bytes": size, "duration": 0.0}

    streams = data.get("streams") or []
    video_streams = [s for s in streams if s.get("codec_type") == "video"]
    if not video_streams:
        return {"valid": False, "reason": "Final MP4 has no valid video stream.", "size_bytes": size, "duration": 0.0}

    try:
        duration = float((data.get("format") or {}).get("duration") or 0.0)
    except (TypeError, ValueError):
        duration = 0.0
    if duration <= 0.0:
        return {"valid": False, "reason": "Final MP4 has invalid or zero duration.", "size_bytes": size, "duration": 0.0}

    vs = video_streams[0]
    return {
        "valid": True,
        "reason": "Verified valid MP4 export.",
        "size_bytes": size,
        "duration": round(duration, 3),
        "video_codec": vs.get("codec_name"),
        "width": vs.get("width"),
        "height": vs.get("height"),
    }


def _collect_temp_targets(job_dir: Path) -> list[Path]:
    """Return ONLY allowlisted temporary files/dirs inside a job directory."""
    targets: list[Path] = []
    out_dir = job_dir / "out"
    if out_dir.exists() and out_dir.is_dir():
        pic = out_dir / "picture.mp4"
        if pic.exists():
            targets.append(pic)
        for child in out_dir.iterdir():
            if child.is_dir() and child.name in TEMP_DIR_NAMES:
                targets.append(child)
            elif child.is_file() and any(child.name.lower().endswith(suf) for suf in TEMP_FILE_SUFFIXES):
                targets.append(child)

    voice_dir = job_dir / "voice"
    if voice_dir.exists() and voice_dir.is_dir():
        for child in voice_dir.iterdir():
            if child.is_file() and any(child.name.lower().endswith(suf) for suf in TEMP_FILE_SUFFIXES):
                targets.append(child)

    for top_tmp in (".tmp", ".txt"):
        d = job_dir / top_tmp
        if d.exists() and d.is_dir():
            targets.append(d)

    return targets


def _delete_targets(job_dir: Path, targets: list[Path]) -> tuple[list[str], list[str], list[str], int]:
    deleted: list[str] = []
    skipped: list[str] = []
    errors: list[str] = []
    bytes_freed = 0

    job_resolved = job_dir.resolve()
    for target in targets:
        try:
            resolved = target.resolve()
            if job_resolved not in resolved.parents:
                skipped.append(f"{target.name}: outside job directory")
                continue
            if _is_permanent_path(job_resolved, resolved):
                skipped.append(f"{resolved.relative_to(job_resolved)}: protected permanent file")
                continue
            if resolved.is_dir():
                size = sum(f.stat().st_size for f in resolved.rglob("*") if f.is_file())
                shutil.rmtree(resolved)
                bytes_freed += size
                deleted.append(str(resolved.relative_to(job_resolved)).replace("\\", "/") + "/")
            elif resolved.is_file():
                size = resolved.stat().st_size
                resolved.unlink()
                bytes_freed += size
                deleted.append(str(resolved.relative_to(job_resolved)).replace("\\", "/"))
        except FileNotFoundError:
            # Idempotent: already removed
            continue
        except Exception as exc:
            errors.append(f"{target.name}: {exc}")
    return deleted, skipped, errors, bytes_freed


def cleanup_local_job(
    job_id: str,
    *,
    generated_root: Path | None = None,
    allow_abandoned: bool = False,
) -> dict[str, Any]:
    """Clean temporary artifacts for a single local Motion Educator job safely."""
    if not vc.JOB_ID_RE.match(job_id):
        raise ValueError("Invalid job ID.")
    root = (vc.GENERATED_ROOT if generated_root is None else generated_root).resolve()
    job_dir = (root / job_id).resolve()
    if root not in job_dir.parents:
        raise ValueError("Job path escapes generated root.")

    result: dict[str, Any] = {
        "scope": "local",
        "job_id": job_id,
        "status": "skipped",
        "verified_export": None,
        "deleted": [],
        "skipped": [],
        "errors": [],
        "bytes_freed": 0,
        "timestamp": _now_utc().isoformat(),
    }

    if not job_dir.exists():
        result["skipped"].append("Job directory does not exist.")
        _record_cleanup_log(root, result)
        return result

    meta_file = job_dir / "job.json"
    if not meta_file.exists():
        result["skipped"].append("Missing job.json; preserving folder for safety.")
        _record_cleanup_log(root, result)
        return result

    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    job_status = str(meta.get("status") or "").lower()

    if job_status == "completed":
        check = verify_export_mp4(job_dir / "out" / "final.mp4")
        result["verified_export"] = check
        if not check["valid"]:
            result["skipped"].append(f"Export verification failed: {check['reason']}")
            logger.warning("Cleanup skipped for %s: %s", job_id, check["reason"])
            _record_cleanup_log(root, result)
            return result
    elif allow_abandoned and job_status in {"failed", "interrupted", "cancelled"}:
        result["skipped"].append("Abandoned job cleanup mode: deleting temp artifacts only.")
    else:
        result["skipped"].append(f"Job status is '{job_status}'; preserving temporary files for recovery.")
        logger.info("Cleanup preserved temps for %s (status=%s)", job_id, job_status)
        _record_cleanup_log(root, result)
        return result

    targets = _collect_temp_targets(job_dir)
    deleted, skipped, errors, freed = _delete_targets(job_dir, targets)
    result["deleted"] = deleted
    result["skipped"].extend(skipped)
    result["errors"] = errors
    result["bytes_freed"] = freed
    result["status"] = "completed_with_errors" if errors else "completed"

    logger.info("Cleanup %s for %s: deleted=%d skipped=%d errors=%d freed=%dB", result["status"], job_id, len(deleted), len(skipped), len(errors), freed)
    _record_cleanup_log(root, result)
    return result


def cleanup_abandoned_local_jobs(
    *,
    generated_root: Path | None = None,
    retention_hours: float | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Clean ONLY temporary artifacts from failed/interrupted jobs older than retention period."""
    root = (vc.GENERATED_ROOT if generated_root is None else generated_root).resolve()
    if not root.exists():
        return []
    hours = get_retention_hours() if retention_hours is None else max(1.0, float(retention_hours))
    cutoff = (now or _now_utc()) - timedelta(hours=hours)
    results: list[dict[str, Any]] = []

    for child in sorted(root.iterdir()):
        if not child.is_dir() or not vc.JOB_ID_RE.match(child.name):
            continue
        meta_file = child / "job.json"
        if not meta_file.exists():
            continue
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except Exception:
            continue
        status = str(meta.get("status") or "").lower()
        if status not in {"failed", "interrupted", "cancelled"}:
            continue
        ts_raw = meta.get("updated_at") or meta.get("created_at")
        try:
            job_time = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00")) if ts_raw else datetime.fromtimestamp(meta_file.stat().st_mtime, tz=timezone.utc)
        except Exception:
            job_time = datetime.fromtimestamp(meta_file.stat().st_mtime, tz=timezone.utc)
        if job_time <= cutoff:
            results.append(cleanup_local_job(child.name, generated_root=root, allow_abandoned=True))
    return results


def cleanup_cloud_temporary_renders(
    client: Any,
    *,
    user_id: str,
    project_id: str,
    job_id: str,
    object_paths: list[str],
    export_verified: bool,
    bucket: str = TEMP_BUCKET,
) -> dict[str, Any]:
    """Delete verified temporary objects strictly inside `temporary-renders` after ownership check."""
    if bucket != TEMP_BUCKET:
        raise ValueError(f"Cloud cleanup is restricted to '{TEMP_BUCKET}' bucket.")
    if client is None:
        raise RuntimeError("Supabase client is unavailable in local mode.")
    uid = sc.validate_uuid(user_id, "user_id")
    pid = sc.validate_uuid(project_id, "project_id")
    sc.assert_project_ownership(client, pid, uid)

    result: dict[str, Any] = {
        "scope": "cloud",
        "bucket": TEMP_BUCKET,
        "user_id": uid,
        "project_id": pid,
        "job_id": job_id,
        "status": "skipped",
        "deleted": [],
        "skipped": [],
        "errors": [],
        "timestamp": _now_utc().isoformat(),
    }

    if not export_verified:
        result["skipped"].append("Export not verified; preserving cloud temporary renders.")
        return result

    prefix = f"{uid}/{pid}/"
    safe_paths: list[str] = []
    for raw_path in object_paths:
        p = str(raw_path or "").strip()
        if not p or ".." in p or not p.startswith(prefix):
            result["skipped"].append(f"Rejected unauthorized or invalid path: {p}")
            continue
        safe_paths.append(p)

    if not safe_paths:
        result["status"] = "completed"
        return result

    try:
        client.storage.from_(TEMP_BUCKET).remove(safe_paths)
        result["deleted"] = safe_paths
        result["status"] = "completed"
    except Exception as exc:
        result["errors"].append(str(exc))
        result["status"] = "failed"
    logger.info("Cloud cleanup %s for %s/%s: deleted=%d skipped=%d errors=%d", result["status"], uid, pid, len(result["deleted"]), len(result["skipped"]), len(result["errors"]))
    return result

