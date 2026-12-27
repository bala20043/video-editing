"""Project directory & safe streaming media storage service."""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import UploadFile

from app import config
from app.utils.files import ensure_within, guess_mime, probe_media, sanitize_original_filename, validate_uuid


def create_project_dirs(project_id: str) -> Path:
    pid = validate_uuid(project_id, "project_id")
    pdir = ensure_within(config.PROJECTS_ROOT, config.PROJECTS_ROOT / pid)
    pdir.mkdir(parents=True, exist_ok=True)
    for sub in config.PROJECT_SUBDIRS:
        (pdir / sub).mkdir(parents=True, exist_ok=True)
    return pdir


def get_job_tmp_dir(job_id: str) -> Path:
    jid = validate_uuid(job_id, "job_id")
    tdir = ensure_within(config.TMP_ROOT, config.TMP_ROOT / jid)
    tdir.mkdir(parents=True, exist_ok=True)
    return tdir


async def save_uploaded_media(
    project_id: str,
    role: str,
    upload: UploadFile,
) -> dict:
    """Stream upload in bounded 1 MB chunks, validate format via ffprobe/Pillow, and store under UUID."""
    if role not in config.ALLOWED_EXTENSIONS:
        raise ValueError(f"Unsupported media role: {role}")
    orig_raw = upload.filename or ""
    safe_orig = sanitize_original_filename(orig_raw)
    ext = Path(safe_orig).suffix.lower()
    if ext not in config.ALLOWED_EXTENSIONS[role]:
        allowed = ", ".join(sorted(config.ALLOWED_EXTENSIONS[role]))
        raise ValueError(f"Unsupported file extension '{ext or '(none)'}' for role '{role}'. Allowed: {allowed}")

    pdir = create_project_dirs(project_id)
    subdir = pdir / config.ROLE_TO_SUBDIR[role]
    asset_id = str(uuid.uuid4())
    stored_filename = f"{asset_id}{ext}"
    dest = ensure_within(subdir, subdir / stored_filename)

    total_bytes = 0
    try:
        with dest.open("wb") as out_f:
            while True:
                chunk = await upload.read(config.UPLOAD_CHUNK_BYTES)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > config.MAX_UPLOAD_BYTES:
                    raise ValueError(f"File exceeds maximum size limit ({config.MAX_UPLOAD_BYTES // (1024 * 1024)} MB).")
                out_f.write(chunk)
        if total_bytes == 0:
            raise ValueError("Uploaded file is empty.")

        meta = probe_media(dest, role)
    except Exception:
        dest.unlink(missing_ok=True)
        raise

    rel_path = dest.relative_to(config.DATA_ROOT).as_posix()
    return {
        "id": asset_id,
        "project_id": validate_uuid(project_id, "project_id"),
        "role": role,
        "original_filename": safe_orig,
        "stored_filename": stored_filename,
        "storage_path": rel_path,
        "mime_type": guess_mime(safe_orig, upload.content_type or "application/octet-stream"),
        "file_size": total_bytes,
        "metadata": meta,
    }


def resolve_stored_media(storage_path: str) -> Path:
    candidate = (config.DATA_ROOT / storage_path).resolve()
    return ensure_within(config.PROJECTS_ROOT, candidate)

