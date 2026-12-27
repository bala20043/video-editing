"""Health & system readiness endpoint."""

from __future__ import annotations

from fastapi import APIRouter

from app import __version__, config
from app.schemas.models import HealthResponse
from app.utils.binaries import (
    get_dependency_status,
    get_missing_ffmpeg_message,
    get_missing_remotion_message,
    resolve_ffmpeg,
    resolve_ffprobe,
)

router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    whisper_path = config.REPO_ROOT / "models" / "whisper" / "base.pt"
    return HealthResponse(
        status="healthy",
        version=__version__,
        schema_version=config.SCHEMA_VERSION,
        ffmpeg_available=resolve_ffmpeg() is not None,
        ffprobe_available=resolve_ffprobe() is not None,
        whisper_model_present=whisper_path.is_file(),
        queue_concurrency=1,
        phase="Phase 11.2 Desktop Packaging",
    )


@router.get("/health/dependencies")
def dependency_status() -> dict[str, object]:
    status = get_dependency_status()
    warnings: list[str] = []
    if not status["ffmpeg_available"] or not status["ffprobe_available"]:
        warnings.append(get_missing_ffmpeg_message())
    if not status["remotion_available"]:
        warnings.append(get_missing_remotion_message())
    return {**status, "warnings": warnings}

