"""Pydantic v2 API schemas matching the three approved FrameLab Figma screens."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

MediaRole = Literal["raw", "reference", "audio", "image"]
JobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]
AspectRatio = Literal["16:9", "9:16", "1:1"]
Resolution = Literal["720p", "1080p"]


class HealthResponse(BaseModel):
    status: str
    version: str
    schema_version: int
    ffmpeg_available: bool
    ffprobe_available: bool
    whisper_model_present: bool
    queue_concurrency: int = 1
    phase: str = "Phase 2 Foundation"


class ProjectCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    description: str = Field(default="", max_length=1000)
    aspect_ratio: AspectRatio = "16:9"
    resolution: Resolution = "1080p"
    fps: int = Field(default=30, ge=24, le=60)


class ProjectResponse(BaseModel):
    id: str
    name: str
    description: str
    aspect_ratio: str
    resolution: str
    fps: int
    status: str
    selected_video_asset_id: str | None = None
    created_at: str
    updated_at: str


class MediaAssetResponse(BaseModel):
    id: str
    project_id: str
    role: MediaRole
    original_filename: str
    mime_type: str
    file_size: int
    metadata: dict[str, Any]
    stream_url: str
    created_at: str


class TimelineSummary(BaseModel):
    track_count: int
    clip_count: int
    duration_sec: float


class TimelineSaveRequest(BaseModel):
    tracks: list[dict[str, Any]]
    clips: list[dict[str, Any]] = Field(default_factory=list)


class AssistantInstructionRequest(BaseModel):
    instruction: str = Field(..., min_length=1, max_length=2000)


class AssistantMessageResponse(BaseModel):
    id: str
    project_id: str
    role: Literal["user", "assistant", "system"]
    content: str
    metadata: dict[str, Any]
    created_at: str


class ReferenceAnalyseRequest(BaseModel):
    project_id: str
    asset_ids: list[str] = Field(..., min_length=1, max_length=5)
    profile_name: str = Field(default="", max_length=120)


class JobResponse(BaseModel):
    id: str
    project_id: str | None = None
    job_type: str
    status: JobStatus
    progress: int
    stage: str
    result: dict[str, Any] | None = None
    error_message: str | None = None
    cancel_requested: bool = False
    created_at: str
    started_at: str | None = None
    completed_at: str | None = None
    updated_at: str


class JobEventResponse(BaseModel):
    id: int
    job_id: str
    event_type: str
    message: str
    data: dict[str, Any]
    created_at: str


class HomeScreenResponse(BaseModel):
    project: ProjectResponse
    selected_video: MediaAssetResponse | None
    timeline_summary: TimelineSummary
    assistant_messages: list[AssistantMessageResponse]
    recent_jobs: list[JobResponse]
    reference_status: str
    qa_status: str

