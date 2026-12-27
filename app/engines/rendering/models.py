"""Pydantic v2 models for render profiles, requests, validation reports & output records."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

RenderPreset = Literal["preview", "standard", "high_quality", "custom"]
RenderStatus = Literal["queued", "running", "completed", "failed", "cancelled"]


class RenderProfile(BaseModel):
    preset: RenderPreset = "standard"
    width: int = Field(default=1280, ge=160, le=3840)
    height: int = Field(default=720, ge=120, le=2160)
    fps: int = Field(default=30, ge=12, le=60)
    video_codec: str = "libx264"
    audio_codec: str = "aac"
    video_bitrate: str = "3500k"
    audio_bitrate: str = "128k"
    crf: int = Field(default=23, ge=14, le=35)
    encoder_preset: str = "veryfast"
    threads: int = Field(default=2, ge=1, le=4)
    target_loudness_lufs: float | None = Field(default=None, ge=-30.0, le=-6.0)
    container: Literal["mp4"] = "mp4"


PRESET_PROFILES: dict[str, RenderProfile] = {
    "preview": RenderProfile(
        preset="preview",
        width=640,
        height=360,
        fps=24,
        video_codec="libx264",
        audio_codec="aac",
        video_bitrate="900k",
        audio_bitrate="96k",
        crf=28,
        encoder_preset="ultrafast",
        threads=2,
    ),
    "standard": RenderProfile(
        preset="standard",
        width=1280,
        height=720,
        fps=30,
        video_codec="libx264",
        audio_codec="aac",
        video_bitrate="3500k",
        audio_bitrate="128k",
        crf=23,
        encoder_preset="veryfast",
        threads=2,
    ),
    "high_quality": RenderProfile(
        preset="high_quality",
        width=1920,
        height=1080,
        fps=30,
        video_codec="libx264",
        audio_codec="aac",
        video_bitrate="8000k",
        audio_bitrate="192k",
        crf=18,
        encoder_preset="fast",
        threads=2,
    ),
}


def resolve_render_profile(
    preset: RenderPreset = "standard",
    overrides: dict[str, Any] | None = None,
) -> RenderProfile:
    base = PRESET_PROFILES.get(preset, PRESET_PROFILES["standard"]).model_dump()
    if overrides:
        for k, v in overrides.items():
            if v is not None and k in base:
                base[k] = v
    if preset != "custom" and overrides:
        base["preset"] = preset
    # Ensure even dimensions for H.264 yuv420p compatibility
    base["width"] = int(base["width"]) - (int(base["width"]) % 2)
    base["height"] = int(base["height"]) - (int(base["height"]) % 2)
    return RenderProfile.model_validate(base)


class StartRenderRequest(BaseModel):
    preset: RenderPreset = "standard"
    width: int | None = Field(default=None, ge=160, le=3840)
    height: int | None = Field(default=None, ge=120, le=2160)
    fps: int | None = Field(default=None, ge=12, le=60)
    video_bitrate: str | None = None
    audio_bitrate: str | None = None
    target_loudness_lufs: float | None = Field(default=None, ge=-30.0, le=-6.0)
    output_name: str | None = Field(default=None, max_length=120)


class ResolvedClipMedia(BaseModel):
    clip_id: str
    track_id: str
    media_asset_id: str
    file_path: str
    role: str
    clip_type: str
    duration_sec: float | None = None
    has_video: bool = False
    has_audio: bool = False
    width: int | None = None
    height: int | None = None
    video_codec: str | None = None
    audio_codec: str | None = None


class ValidationReport(BaseModel):
    valid: bool
    file_exists: bool = False
    file_size_bytes: int = 0
    has_video_stream: bool = False
    has_audio_stream: bool = False
    expected_audio: bool = False
    duration_ms: int = 0
    expected_duration_ms: int = 0
    duration_diff_ms: int = 0
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    decode_ok: bool = False
    errors: list[str] = Field(default_factory=list)


class RenderOutputRecord(BaseModel):
    id: str
    job_id: str
    project_id: str
    timeline_version: int
    profile_name: str
    storage_path: str | None = None
    output_filename: str | None = None
    file_size: int = 0
    duration_ms: int = 0
    status: RenderStatus
    profile: dict[str, Any] = Field(default_factory=dict)
    validation: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = None
    created_at: str
    updated_at: str

