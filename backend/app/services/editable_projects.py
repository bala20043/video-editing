"""Phase E: Editable AI Video Projects & Non-Destructive Versioning.

Design invariants:
- Every generated video can be saved as a validated, self-contained JSON manifest
  containing storyboard data, narration/voice settings, template ID/settings,
  asset IDs (permanent originals & references), audio/music/caption settings,
  render settings, and version/app metadata.
- Manifests NEVER store secrets, tokens, or arbitrary executable user HTML/JS/Python.
- Re-rendering reconstructs jobs safely via existing video_creation.create_job()
  using validated structured fields only.
- Restoring an older version is NON-DESTRUCTIVE: it appends a new version
  (max_version + 1) copied from the historical manifest so newer versions are preserved.
- Works seamlessly in both Cloud mode (Supabase DB + private `editable-projects` bucket)
  and Local mode (Windows Electron desktop app under <data_root>/editable_projects/).
"""

from __future__ import annotations

import copy
import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.data_paths import data_root
from app.services import supabase_client as sc
from app.services import video_creation as vc

REPO_ROOT = Path(__file__).resolve().parents[3]
LOCAL_EDITABLE_ROOT = data_root(REPO_ROOT) / "editable_projects"

APP_VERSION = "1.2.0"
MANIFEST_VERSION = "1.0"
LOCAL_DESKTOP_USER_ID = "00000000-0000-4000-8000-000000000001"
EDITABLE_BUCKET = "editable-projects"

ALLOWED_PROJECT_TYPES = frozenset({"ai_video", "reference_edit", "auto_edit", "multitrack"})
FORBIDDEN_KEYS = frozenset({
    "__proto__",
    "constructor",
    "prototype",
    "html",
    "raw_html",
    "javascript",
    "js_code",
    "python",
    "python_code",
    "script_code",
    "exec_code",
    "api_key",
    "secret",
    "secret_key",
    "service_role",
    "supabase_secret_key",
    "access_token",
    "refresh_token",
    "password",
})
_UNSAFE_CODE_RE = re.compile(
    r"<\s*script\b|javascript\s*:|on(?:load|error|click)\s*=|\b(?:eval|exec|__import__)\s*\(",
    re.IGNORECASE,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _scan_safe_payload(obj: Any, path: str = "manifest") -> None:
    """Recursively reject forbidden keys (secrets/code) and executable injection patterns."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_norm = str(k).strip().lower()
            if key_norm in FORBIDDEN_KEYS:
                raise ValueError(f"Forbidden key '{k}' at {path}.")
            _scan_safe_payload(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _scan_safe_payload(item, f"{path}[{idx}]")
    elif isinstance(obj, str):
        if _UNSAFE_CODE_RE.search(obj):
            raise ValueError(f"Unsafe executable markup or script pattern detected at {path}.")


def _safe_scalar_dict(raw: Any, field_name: str) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"{field_name} must be a JSON object.")
    cleaned: dict[str, Any] = {}
    for k, v in raw.items():
        if not isinstance(v, (str, int, float, bool)) and v is not None:
            raise ValueError(f"{field_name}.{k} must be a scalar value.")
        cleaned[str(k)] = v
    return cleaned


def _validate_id_list(raw: Any, field_name: str) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(f"{field_name} must be a list of asset IDs.")
    out: list[str] = []
    for item in raw:
        val = str(item).strip()
        if not val or ".." in val or "/" in val or "\\" in val or len(val) > 128:
            raise ValueError(f"Invalid asset ID in {field_name}.")
        out.append(val)
    return out


def validate_and_build_manifest(
    payload: dict[str, Any],
    *,
    project_id: str,
    user_id: str,
    version_number: int,
    created_at: str | None = None,
) -> dict[str, Any]:
    """Validate incoming structured project data and construct a clean editable manifest."""
    if not isinstance(payload, dict):
        raise ValueError("Project payload must be a JSON object.")
    _scan_safe_payload(payload)

    title = str(payload.get("title") or "").strip()
    if not title or len(title) > 160:
        raise ValueError("Project title must be between 1 and 160 characters.")
    description = str(payload.get("description") or "").strip()[:1000]
    project_type = str(payload.get("project_type") or "ai_video").strip()
    if project_type not in ALLOWED_PROJECT_TYPES:
        raise ValueError(f"Unsupported project_type: {project_type}")

    # Narration & voice
    nar_in = payload.get("narration") or {}
    if not isinstance(nar_in, dict):
        raise ValueError("narration must be an object.")
    language = str(nar_in.get("language") or "en").strip()
    voice = str(nar_in.get("voice") or ("ta-IN-PallaviNeural" if language == "ta" else "en-US-AriaNeural")).strip()
    if voice not in vc.VOICE_BY_ID:
        raise ValueError(f"Unsupported voice: {voice}")
    if vc.VOICE_BY_ID[voice]["language"] != language:
        raise ValueError(f"Voice '{voice}' does not match language '{language}'.")
    script = str(nar_in.get("script") or "").strip()
    if len(script) > 20000:
        raise ValueError("Narration script must be 20000 characters or fewer.")
    rate = str(nar_in.get("rate") or "+0%").strip()[:16]

    # Template identifier & settings (strict allowlist)
    tpl_in = payload.get("template") or {}
    if not isinstance(tpl_in, dict):
        raise ValueError("template must be an object.")
    template_id = str(tpl_in.get("template_id") or "glass").strip()
    if template_id not in vc.TEMPLATE_ACCENTS:
        raise ValueError(f"Unsupported template_id: {template_id}")
    aspect_ratio = str(tpl_in.get("aspect_ratio") or "16:9").strip()
    if aspect_ratio not in vc.ASPECT_RATIOS:
        raise ValueError(f"Unsupported aspect_ratio: {aspect_ratio}")
    include_text_overlays = bool(tpl_in.get("include_text_overlays", True))
    theme_settings = _safe_scalar_dict(tpl_in.get("theme_settings"), "template.theme_settings")

    # Storyboard JSON
    sb_in = payload.get("storyboard")
    if sb_in is None:
        storyboard: dict[str, Any] = {"duration": 30, "acts": [], "shots": []}
    elif isinstance(sb_in, dict):
        storyboard = copy.deepcopy(sb_in)
    else:
        raise ValueError("storyboard must be a JSON object.")

    # Audio & music settings
    aud_in = payload.get("audio") or {}
    if not isinstance(aud_in, dict):
        raise ValueError("audio must be an object.")
    audio = {
        "include_music": bool(aud_in.get("include_music", True)),
        "music_track_id": str(aud_in.get("music_track_id") or "default").strip()[:80],
        "music_volume_db": float(aud_in.get("music_volume_db", -16.0)),
        "sfx_enabled": bool(aud_in.get("sfx_enabled", False)),
    }

    # Caption settings
    cap_in = payload.get("captions") or {}
    if not isinstance(cap_in, dict):
        raise ValueError("captions must be an object.")
    segments = cap_in.get("segments") or []
    if not isinstance(segments, list):
        raise ValueError("captions.segments must be a list.")
    captions = {
        "enabled": bool(cap_in.get("enabled", include_text_overlays)),
        "language": str(cap_in.get("language") or language).strip()[:16],
        "style": _safe_scalar_dict(cap_in.get("style"), "captions.style"),
        "segments": copy.deepcopy(segments),
    }

    # Render settings & output metadata
    ren_in = payload.get("render_settings") or {}
    if not isinstance(ren_in, dict):
        raise ValueError("render_settings must be an object.")
    target_duration_sec = int(ren_in.get("target_duration_sec", 30))
    if not 15 <= target_duration_sec <= 600:
        raise ValueError("render_settings.target_duration_sec must be between 15 and 600.")
    fps = int(ren_in.get("fps", 30))
    if not 12 <= fps <= 60:
        raise ValueError("render_settings.fps must be between 12 and 60.")
    dims = vc.ASPECT_RATIOS[aspect_ratio]
    render_settings = {
        "target_duration_sec": target_duration_sec,
        "fps": fps,
        "width": int(dims["width"]),
        "height": int(dims["height"]),
        "codec": str(ren_in.get("codec") or "h264").strip()[:16],
        "output_metadata": _safe_scalar_dict(ren_in.get("output_metadata"), "render_settings.output_metadata"),
    }

    media_asset_ids = _validate_id_list(payload.get("media_asset_ids"), "media_asset_ids")
    reference_asset_ids = _validate_id_list(payload.get("reference_asset_ids"), "reference_asset_ids")
    source_job_id = str(payload["source_job_id"]).strip()[:64] if payload.get("source_job_id") else None

    ts = created_at or _now_iso()
    return {
        "manifest_version": MANIFEST_VERSION,
        "app_version": APP_VERSION,
        "project_id": sc.validate_uuid(project_id, "project_id"),
        "user_id": sc.validate_uuid(user_id, "user_id"),
        "version_number": int(version_number),
        "title": title,
        "description": description,
        "project_type": project_type,
        "storyboard": storyboard,
        "narration": {
            "language": language,
            "voice": voice,
            "script": script,
            "rate": rate,
        },
        "template": {
            "template_id": template_id,
            "aspect_ratio": aspect_ratio,
            "include_text_overlays": include_text_overlays,
            "theme_settings": theme_settings,
        },
        "media_asset_ids": media_asset_ids,
        "reference_asset_ids": reference_asset_ids,
        "audio": audio,
        "captions": captions,
        "render_settings": render_settings,
        "source_job_id": source_job_id,
        "updated_at": ts,
    }


# ---------------------------------------------------------------------------
# Local storage helpers (Windows Electron desktop & offline fallback)
# ---------------------------------------------------------------------------

def _local_owner_dir(user_id: str) -> Path:
    uid = sc.validate_uuid(user_id, "user_id")
    base = LOCAL_EDITABLE_ROOT.resolve()
    d = (base / uid).resolve()
    if base not in d.parents:
        raise ValueError("Invalid owner path.")
    return d


def _local_project_dir(user_id: str, project_id: str) -> Path:
    owner_dir = _local_owner_dir(user_id)
    pid = sc.validate_uuid(project_id, "project_id")
    pdir = (owner_dir / pid).resolve()
    if owner_dir not in pdir.parents:
        raise ValueError("Invalid project path.")
    return pdir


def _local_read_meta(user_id: str, project_id: str) -> dict[str, Any]:
    pdir = _local_project_dir(user_id, project_id)
    meta_file = pdir / "project.json"
    if not meta_file.exists():
        raise PermissionError("Project not found or access denied.")
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    if meta.get("user_id") != sc.validate_uuid(user_id, "user_id"):
        raise PermissionError("Project not found or access denied.")
    return meta


def _local_write_version(pdir: Path, version_number: int, manifest: dict[str, Any], description: str) -> dict[str, Any]:
    vdir = pdir / "versions"
    vdir.mkdir(parents=True, exist_ok=True)
    vfile = vdir / f"v{version_number}.json"
    vfile.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return {
        "id": str(uuid.uuid4()),
        "project_id": manifest["project_id"],
        "user_id": manifest["user_id"],
        "version_number": version_number,
        "manifest_storage_path": f"local://{manifest['user_id']}/{manifest['project_id']}/versions/v{version_number}.json",
        "description": description[:240],
        "created_at": manifest["updated_at"],
    }


def _upload_manifest_cloud(
    client: Any,
    user_id: str,
    project_id: str,
    version_id: str,
    version_number: int,
    manifest: dict[str, Any],
) -> str:
    storage_path = sc.build_user_storage_path(
        user_id, project_id, version_id, f"manifest-v{version_number}.json"
    )
    raw = json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8")
    sc.validate_upload(EDITABLE_BUCKET, "application/json", len(raw))
    client.storage.from_(EDITABLE_BUCKET).upload(
        storage_path,
        raw,
        file_options={"content-type": "application/json", "upsert": "true"},
    )
    return storage_path


def _download_manifest_cloud(client: Any, storage_path: str) -> dict[str, Any]:
    raw = client.storage.from_(EDITABLE_BUCKET).download(storage_path)
    return json.loads(raw.decode("utf-8"))


# ---------------------------------------------------------------------------
# Public service operations (dual-mode: Cloud Supabase or Local Desktop)
# ---------------------------------------------------------------------------

def create_project(
    user_id: str,
    payload: dict[str, Any],
    *,
    cloud_client: Any | None = None,
    version_description: str = "Initial version",
) -> dict[str, Any]:
    uid = sc.validate_uuid(user_id, "user_id")
    pid = str(uuid.uuid4())
    vid = str(uuid.uuid4())
    now = _now_iso()
    manifest = validate_and_build_manifest(payload, project_id=pid, user_id=uid, version_number=1, created_at=now)

    if cloud_client is not None:
        proj_row = {
            "id": pid,
            "user_id": uid,
            "title": manifest["title"],
            "description": manifest["description"],
            "project_type": manifest["project_type"],
            "status": "draft",
        }
        res = cloud_client.table("projects").insert(proj_row).execute()
        project = (getattr(res, "data", None) or [proj_row])[0]
        storage_path = _upload_manifest_cloud(cloud_client, uid, pid, vid, 1, manifest)
        ver_row = {
            "id": vid,
            "project_id": pid,
            "user_id": uid,
            "version_number": 1,
            "manifest_storage_path": storage_path,
            "description": version_description[:240],
        }
        vres = cloud_client.table("project_versions").insert(ver_row).execute()
        version = (getattr(vres, "data", None) or [ver_row])[0]
        return {"project": project, "manifest": manifest, "version": version}

    # Local mode
    pdir = _local_project_dir(uid, pid)
    pdir.mkdir(parents=True, exist_ok=True)
    version = _local_write_version(pdir, 1, manifest, version_description)
    meta = {
        "id": pid,
        "user_id": uid,
        "title": manifest["title"],
        "description": manifest["description"],
        "project_type": manifest["project_type"],
        "status": "draft",
        "latest_version": 1,
        "versions": [version],
        "created_at": now,
        "updated_at": now,
    }
    (pdir / "project.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"project": meta, "manifest": manifest, "version": version}


def list_projects(user_id: str, *, cloud_client: Any | None = None) -> list[dict[str, Any]]:
    uid = sc.validate_uuid(user_id, "user_id")
    if cloud_client is not None:
        res = (
            cloud_client.table("projects")
            .select("*")
            .eq("user_id", uid)
            .order("updated_at", desc=True)
            .execute()
        )
        return getattr(res, "data", None) or []

    owner_dir = _local_owner_dir(uid)
    if not owner_dir.exists():
        return []
    projects: list[dict[str, Any]] = []
    for child in owner_dir.iterdir():
        meta_file = child / "project.json"
        if not meta_file.exists():
            continue
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            if meta.get("user_id") == uid:
                projects.append(meta)
        except Exception:
            continue
    projects.sort(key=lambda p: p.get("updated_at", ""), reverse=True)
    return projects


def open_project(user_id: str, project_id: str, *, cloud_client: Any | None = None) -> dict[str, Any]:
    uid = sc.validate_uuid(user_id, "user_id")
    pid = sc.validate_uuid(project_id, "project_id")
    if cloud_client is not None:
        project = sc.assert_project_ownership(cloud_client, pid, uid)
        vres = (
            cloud_client.table("project_versions")
            .select("*")
            .eq("project_id", pid)
            .eq("user_id", uid)
            .order("version_number", desc=True)
            .limit(1)
            .execute()
        )
        versions = getattr(vres, "data", None) or []
        if not versions:
            raise FileNotFoundError("No saved manifest version found for project.")
        latest = versions[0]
        manifest = _download_manifest_cloud(cloud_client, latest["manifest_storage_path"])
        return {"project": project, "manifest": manifest, "version": latest}

    meta = _local_read_meta(uid, pid)
    pdir = _local_project_dir(uid, pid)
    latest_num = int(meta.get("latest_version", 1))
    vfile = pdir / "versions" / f"v{latest_num}.json"
    if not vfile.exists():
        raise FileNotFoundError("Latest manifest version file is missing.")
    manifest = json.loads(vfile.read_text(encoding="utf-8"))
    version = next((v for v in meta.get("versions", []) if v.get("version_number") == latest_num), None)
    return {"project": meta, "manifest": manifest, "version": version}


def list_versions(user_id: str, project_id: str, *, cloud_client: Any | None = None) -> list[dict[str, Any]]:
    uid = sc.validate_uuid(user_id, "user_id")
    pid = sc.validate_uuid(project_id, "project_id")
    if cloud_client is not None:
        sc.assert_project_ownership(cloud_client, pid, uid)
        res = (
            cloud_client.table("project_versions")
            .select("*")
            .eq("project_id", pid)
            .eq("user_id", uid)
            .order("version_number", desc=True)
            .execute()
        )
        return getattr(res, "data", None) or []

    meta = _local_read_meta(uid, pid)
    versions = list(meta.get("versions", []))
    versions.sort(key=lambda v: int(v.get("version_number", 0)), reverse=True)
    return versions


def create_version(
    user_id: str,
    project_id: str,
    payload: dict[str, Any],
    *,
    cloud_client: Any | None = None,
    description: str = "Updated version",
) -> dict[str, Any]:
    uid = sc.validate_uuid(user_id, "user_id")
    pid = sc.validate_uuid(project_id, "project_id")
    existing_versions = list_versions(uid, pid, cloud_client=cloud_client)
    next_num = (max((int(v["version_number"]) for v in existing_versions), default=0)) + 1
    vid = str(uuid.uuid4())
    now = _now_iso()
    manifest = validate_and_build_manifest(payload, project_id=pid, user_id=uid, version_number=next_num, created_at=now)

    if cloud_client is not None:
        storage_path = _upload_manifest_cloud(cloud_client, uid, pid, vid, next_num, manifest)
        ver_row = {
            "id": vid,
            "project_id": pid,
            "user_id": uid,
            "version_number": next_num,
            "manifest_storage_path": storage_path,
            "description": description[:240],
        }
        vres = cloud_client.table("project_versions").insert(ver_row).execute()
        version = (getattr(vres, "data", None) or [ver_row])[0]
        cloud_client.table("projects").update({
            "title": manifest["title"],
            "description": manifest["description"],
            "project_type": manifest["project_type"],
        }).eq("id", pid).eq("user_id", uid).execute()
        project = sc.assert_project_ownership(cloud_client, pid, uid)
        return {"project": project, "manifest": manifest, "version": version}

    meta = _local_read_meta(uid, pid)
    pdir = _local_project_dir(uid, pid)
    version = _local_write_version(pdir, next_num, manifest, description)
    meta["title"] = manifest["title"]
    meta["description"] = manifest["description"]
    meta["project_type"] = manifest["project_type"]
    meta["latest_version"] = next_num
    meta["updated_at"] = now
    meta.setdefault("versions", []).append(version)
    (pdir / "project.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"project": meta, "manifest": manifest, "version": version}


def restore_version(
    user_id: str,
    project_id: str,
    target_version_number: int,
    *,
    cloud_client: Any | None = None,
) -> dict[str, Any]:
    """Non-destructively restore an older version by creating a new latest version from it."""
    uid = sc.validate_uuid(user_id, "user_id")
    pid = sc.validate_uuid(project_id, "project_id")
    target = int(target_version_number)
    versions = list_versions(uid, pid, cloud_client=cloud_client)
    match = next((v for v in versions if int(v.get("version_number", 0)) == target), None)
    if not match:
        raise FileNotFoundError(f"Version {target} not found for project.")

    if cloud_client is not None:
        old_manifest = _download_manifest_cloud(cloud_client, match["manifest_storage_path"])
    else:
        pdir = _local_project_dir(uid, pid)
        vfile = pdir / "versions" / f"v{target}.json"
        if not vfile.exists():
            raise FileNotFoundError(f"Version {target} manifest file not found.")
        old_manifest = json.loads(vfile.read_text(encoding="utf-8"))

    return create_version(
        uid,
        pid,
        old_manifest,
        cloud_client=cloud_client,
        description=f"Restored from v{target}",
    )


def duplicate_project(
    user_id: str,
    project_id: str,
    *,
    new_title: str | None = None,
    cloud_client: Any | None = None,
) -> dict[str, Any]:
    opened = open_project(user_id, project_id, cloud_client=cloud_client)
    manifest = copy.deepcopy(opened["manifest"])
    manifest["title"] = (new_title or f"{manifest['title']} (Copy)")[:160]
    return create_project(
        user_id,
        manifest,
        cloud_client=cloud_client,
        version_description=f"Duplicated from {project_id}",
    )


def create_manifest_from_job(
    user_id: str,
    job_id: str,
    *,
    cloud_client: Any | None = None,
) -> dict[str, Any]:
    """Snapshot an existing local Motion Educator job into an editable project manifest."""
    job = vc.get_job(job_id)
    if not job:
        raise FileNotFoundError(f"Job '{job_id}' not found.")
    params = job.get("params") or {}
    job_dir = vc._safe_job_dir(job_id)
    sb_file = job_dir / "storyboard.json"
    storyboard = json.loads(sb_file.read_text(encoding="utf-8")) if sb_file.exists() else {"duration": params.get("target_duration_sec", 30), "acts": [], "shots": []}
    media_ids = [m.get("original_name") or m.get("filename") for m in (params.get("media_files") or []) if m.get("filename")]
    payload = {
        "title": params.get("topic") or f"AI Video {job_id}",
        "description": f"Editable project created from generation job {job_id}",
        "project_type": "ai_video",
        "storyboard": storyboard,
        "narration": {
            "language": params.get("language", "en"),
            "voice": params.get("voice", "en-US-AriaNeural"),
            "script": params.get("script", ""),
        },
        "template": {
            "template_id": params.get("template", "glass"),
            "aspect_ratio": params.get("aspect_ratio", "16:9"),
            "include_text_overlays": bool(params.get("include_text_overlays", True)),
        },
        "media_asset_ids": media_ids,
        "reference_asset_ids": [],
        "audio": {"include_music": bool(params.get("include_music", True))},
        "captions": {
            "enabled": bool(params.get("include_text_overlays", True)),
            "language": params.get("language", "en"),
        },
        "render_settings": {
            "target_duration_sec": int(params.get("target_duration_sec", 30)),
            "fps": 30,
            "output_metadata": dict(job.get("output") or {}),
        },
        "source_job_id": job_id,
    }
    return create_project(
        user_id,
        payload,
        cloud_client=cloud_client,
        version_description=f"Captured from job {job_id}",
    )


def rerender_project(
    user_id: str,
    project_id: str,
    *,
    cloud_client: Any | None = None,
    enqueue: bool = True,
) -> dict[str, Any]:
    """Re-render a project strictly from validated structured manifest data (never raw user code)."""
    opened = open_project(user_id, project_id, cloud_client=cloud_client)
    manifest = opened["manifest"]
    nar = manifest["narration"]
    tpl = manifest["template"]
    aud = manifest["audio"]
    ren = manifest["render_settings"]

    job = vc.create_job(
        topic=manifest["title"],
        script=nar["script"],
        aspect_ratio=tpl["aspect_ratio"],
        language=nar["language"],
        voice=nar["voice"],
        template=tpl["template_id"],
        include_music=bool(aud.get("include_music", True)),
        include_text_overlays=bool(tpl.get("include_text_overlays", True)),
        target_duration_sec=int(ren.get("target_duration_sec", 30)),
        enqueue=enqueue,
    )

    if cloud_client is not None:
        uid = sc.validate_uuid(user_id, "user_id")
        pid = sc.validate_uuid(project_id, "project_id")
        cloud_client.table("generation_jobs").insert({
            "project_id": pid,
            "user_id": uid,
            "status": "queued",
            "generation_settings": {
                "local_job_id": job["job_id"],
                "version_number": manifest["version_number"],
                "template_id": tpl["template_id"],
                "aspect_ratio": tpl["aspect_ratio"],
                "language": nar["language"],
                "voice": nar["voice"],
            },
        }).execute()

    return {"project_id": manifest["project_id"], "version_number": manifest["version_number"], "job": job}

