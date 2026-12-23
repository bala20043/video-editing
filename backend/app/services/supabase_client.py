"""Supabase backend client with strict ownership checks and safe local-mode fallback.

Security invariants:
- Never expose SUPABASE_SECRET_KEY to frontend code or public configuration responses.
- Never trust client-supplied user_id or project_id; verify user identity via JWT and
  verify project ownership before every database or storage operation.
- When Supabase credentials are absent, operate safely in local-only mode so the
  Windows Electron desktop app continues working without cloud dependencies.
"""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass
from typing import Any

from dotenv import load_dotenv

load_dotenv()

PRIVATE_BUCKETS: tuple[str, ...] = (
    "reference-files",
    "source-media",
    "editable-projects",
    "generated-videos",
    "temporary-renders",
)

ALLOWED_BUCKET_MIMES: dict[str, frozenset[str]] = {
    "reference-files": frozenset({"video/mp4", "video/quicktime", "video/webm", "image/png", "image/jpeg", "image/webp"}),
    "source-media": frozenset({
        "video/mp4", "video/quicktime", "video/webm",
        "image/png", "image/jpeg", "image/webp",
        "audio/mpeg", "audio/wav", "audio/x-wav", "audio/mp4",
    }),
    "editable-projects": frozenset({
        "application/json", "text/plain", "text/html", "text/css",
        "application/javascript", "text/vtt", "application/x-subrip",
        "audio/mpeg", "audio/wav", "image/png", "image/jpeg", "image/webp",
    }),
    "generated-videos": frozenset({"video/mp4", "video/webm", "image/png", "image/jpeg"}),
    "temporary-renders": frozenset({
        "video/mp4", "video/webm", "audio/mpeg", "audio/wav",
        "image/png", "image/jpeg", "application/json", "text/plain",
    }),
}

MAX_BUCKET_FILE_BYTES = 50 * 1024 * 1024  # 50 MB (Supabase Free tier single-object limit)

_SAFE_FILENAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")


@dataclass(frozen=True)
class SupabaseConfig:
    url: str
    publishable_key: str
    secret_key: str

    @property
    def is_configured(self) -> bool:
        return bool(self.url and self.publishable_key)

    @property
    def has_secret_key(self) -> bool:
        return bool(self.url and self.secret_key)

    @property
    def mode(self) -> str:
        return "cloud" if self.is_configured else "local"

    def public_dict(self) -> dict[str, Any]:
        """Safe configuration payload for browser clients (never includes secret_key)."""
        return {
            "mode": self.mode,
            "supabase_enabled": self.is_configured,
            "supabase_url": self.url if self.is_configured else None,
            "supabase_publishable_key": self.publishable_key if self.is_configured else None,
            "buckets": list(PRIVATE_BUCKETS),
            "max_file_bytes": MAX_BUCKET_FILE_BYTES,
        }


def load_supabase_config(environ: dict[str, str] | None = None) -> SupabaseConfig:
    env = os.environ if environ is None else environ
    url = (env.get("SUPABASE_URL") or "").strip().rstrip("/")
    pub = (env.get("SUPABASE_PUBLISHABLE_KEY") or "").strip()
    sec = (env.get("SUPABASE_SECRET_KEY") or "").strip()
    return SupabaseConfig(url=url, publishable_key=pub, secret_key=sec)


def get_publishable_client(config: SupabaseConfig | None = None) -> Any | None:
    """Return a publishable Supabase client (RLS-enforced) or None in local mode."""
    cfg = load_supabase_config() if config is None else config
    if not cfg.is_configured:
        return None
    from supabase import create_client

    return create_client(cfg.url, cfg.publishable_key)


def get_admin_client(config: SupabaseConfig | None = None) -> Any | None:
    """Return a server-only secret Supabase client or None when unconfigured.

    NEVER call this for unauthenticated requests or return its key to clients.
    """
    cfg = load_supabase_config() if config is None else config
    if not cfg.has_secret_key:
        return None
    from supabase import create_client

    return create_client(cfg.url, cfg.secret_key)


def validate_uuid(value: str, field_name: str = "id") -> str:
    try:
        parsed = uuid.UUID(str(value).strip())
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError(f"Invalid UUID for {field_name}.") from exc
    return str(parsed)


def sanitize_filename(filename: str) -> str:
    base = os.path.basename((filename or "").replace("\\", "/")).strip()
    if not base or base in {".", ".."}:
        raise ValueError("Invalid filename.")
    cleaned = _SAFE_FILENAME_RE.sub("_", base).strip("._")
    if not cleaned:
        raise ValueError("Filename contains no valid characters.")
    if len(cleaned) > 180:
        stem, dot, ext = cleaned.rpartition(".")
        cleaned = f"{stem[:160]}{dot}{ext[:18]}" if dot else cleaned[:180]
    return cleaned


def validate_upload(bucket: str, mime_type: str, file_size: int) -> None:
    if bucket not in ALLOWED_BUCKET_MIMES:
        raise ValueError(f"Unsupported storage bucket: {bucket}")
    norm_mime = (mime_type or "").split(";")[0].strip().lower()
    if norm_mime not in ALLOWED_BUCKET_MIMES[bucket]:
        raise ValueError(f"MIME type '{norm_mime or 'unknown'}' is not allowed in bucket '{bucket}'.")
    if file_size <= 0:
        raise ValueError("Uploaded file must not be empty.")
    if file_size > MAX_BUCKET_FILE_BYTES:
        raise ValueError(f"File exceeds the {MAX_BUCKET_FILE_BYTES // (1024 * 1024)} MB per-file limit.")


def build_user_storage_path(user_id: str, project_id: str, asset_id: str, filename: str) -> str:
    """Build a strictly validated private storage path: user_id/project_id/asset_id/filename."""
    uid = validate_uuid(user_id, "user_id")
    pid = validate_uuid(project_id, "project_id")
    aid = validate_uuid(asset_id, "asset_id")
    safe_name = sanitize_filename(filename)
    return f"{uid}/{pid}/{aid}/{safe_name}"


def verify_user_jwt(access_token: str, config: SupabaseConfig | None = None) -> dict[str, Any]:
    """Verify a Supabase Bearer JWT via Auth API and return normalized user info."""
    token = (access_token or "").strip()
    if not token:
        raise PermissionError("Missing authentication token.")
    client = get_publishable_client(config)
    if client is None:
        raise RuntimeError("Supabase is not configured (running in local mode).")
    resp = client.auth.get_user(token)
    user = getattr(resp, "user", None)
    if user is None or not getattr(user, "id", None):
        raise PermissionError("Invalid or expired authentication token.")
    return {
        "id": validate_uuid(user.id, "user_id"),
        "email": getattr(user, "email", None),
    }


def assert_project_ownership(client: Any, project_id: str, authenticated_user_id: str) -> dict[str, Any]:
    """Verify that project_id exists and belongs to authenticated_user_id."""
    if client is None:
        raise RuntimeError("Supabase client is unavailable in local mode.")
    pid = validate_uuid(project_id, "project_id")
    uid = validate_uuid(authenticated_user_id, "user_id")
    res = (
        client.table("projects")
        .select("id, user_id, title, status")
        .eq("id", pid)
        .eq("user_id", uid)
        .limit(1)
        .execute()
    )
    rows = getattr(res, "data", None) or []
    if not rows:
        raise PermissionError("Project not found or access denied.")
    return rows[0]


def create_signed_media_url(
    client: Any,
    bucket: str,
    storage_path: str,
    authenticated_user_id: str,
    expires_in: int = 3600,
) -> str:
    """Create a short-lived signed URL after verifying bucket and owner path prefix."""
    if client is None:
        raise RuntimeError("Supabase client is unavailable in local mode.")
    if bucket not in PRIVATE_BUCKETS:
        raise ValueError(f"Unsupported storage bucket: {bucket}")
    uid = validate_uuid(authenticated_user_id, "user_id")
    parts = [p for p in storage_path.split("/") if p]
    if len(parts) < 4 or parts[0] != uid or ".." in parts:
        raise PermissionError("Storage object access denied.")
    project_id = validate_uuid(parts[1], "project_id")
    assert_project_ownership(client, project_id, uid)
    bounded_ttl = max(60, min(86400, int(expires_in)))
    resp = client.storage.from_(bucket).create_signed_url(storage_path, bounded_ttl)
    signed = (resp or {}).get("signedURL") or (resp or {}).get("signedUrl")
    if not signed:
        raise RuntimeError("Failed to generate signed URL.")
    return signed

