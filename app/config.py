"""Central configuration for FrameLab Phase 2 backend."""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_ROOT = Path(os.environ.get("FRAMELAB_DATA_ROOT") or (REPO_ROOT / "data")).resolve()
DB_PATH = Path(os.environ.get("FRAMELAB_DB_PATH") or (DATA_ROOT / "editor.sqlite")).resolve()
PROJECTS_ROOT = DATA_ROOT / "projects"
TMP_ROOT = DATA_ROOT / "tmp"

PROJECT_SUBDIRS: tuple[str, ...] = (
    "raw", "refs", "audio", "images", "profiles", "footage_profiles", "editing_plans", "exports", "versions",
)

UPLOAD_CHUNK_BYTES = 1024 * 1024  # 1 MB bounded streaming chunks
MAX_UPLOAD_BYTES = int(os.environ.get("FRAMELAB_MAX_UPLOAD_BYTES", str(500 * 1024 * 1024)))  # 500 MB local cap

ALLOWED_EXTENSIONS: dict[str, frozenset[str]] = {
    "raw": frozenset({".mp4", ".mov", ".mkv", ".webm"}),
    "reference": frozenset({".mp4", ".mov", ".mkv", ".webm"}),
    "audio": frozenset({".mp3", ".wav", ".m4a", ".ogg", ".flac"}),
    "image": frozenset({".png", ".jpg", ".jpeg", ".webp"}),
}

ROLE_TO_SUBDIR: dict[str, str] = {
    "raw": "raw",
    "reference": "refs",
    "audio": "audio",
    "image": "images",
}

DEFAULT_CORS_ORIGINS: list[str] = [
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://127.0.0.1:8000",
    "http://localhost:8000",
]

SCHEMA_VERSION = 8


def ensure_data_dirs() -> None:
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    PROJECTS_ROOT.mkdir(parents=True, exist_ok=True)
    TMP_ROOT.mkdir(parents=True, exist_ok=True)


def get_cors_origins() -> list[str]:
    raw = (os.environ.get("FRAMELAB_CORS_ORIGINS") or "").strip()
    if not raw:
        return list(DEFAULT_CORS_ORIGINS)
    return [o.strip().rstrip("/") for o in raw.split(",") if o.strip()] or list(DEFAULT_CORS_ORIGINS)

