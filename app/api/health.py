"""Health & system readiness endpoint."""

from __future__ import annotations

import shutil

from fastapi import APIRouter

from app import __version__, config
from app.schemas.models import HealthResponse

router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    whisper_path = config.REPO_ROOT / "models" / "whisper" / "base.pt"
    return HealthResponse(
        status="healthy",
        version=__version__,
        schema_version=config.SCHEMA_VERSION,
        ffmpeg_available=shutil.which("ffmpeg") is not None,
        ffprobe_available=shutil.which("ffprobe") is not None,
        whisper_model_present=whisper_path.is_file(),
        queue_concurrency=1,
        phase="Phase 4 Footage Intel & Agent",
    )

