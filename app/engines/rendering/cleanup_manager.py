"""Safe per-job temporary file cleanup (never touches original media or failed diagnostics)."""

from __future__ import annotations

import shutil
from pathlib import Path

from app import config
from app.utils.files import ensure_within, validate_uuid


def cleanup_render_tmp(job_id: str, success: bool) -> bool:
    """Remove only this job's temporary directory after successful validation."""
    if not success:
        return False
    jid = validate_uuid(job_id, "job_id")
    target = ensure_within(config.TMP_ROOT, config.TMP_ROOT / jid)
    if target.is_dir():
        shutil.rmtree(target, ignore_errors=True)
        return True
    return False

