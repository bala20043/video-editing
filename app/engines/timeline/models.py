"""Pydantic v2 models for EDL, Tracks, Clips, Timeline & Persistent History.

Time representation: integer milliseconds (`int`, >= 0) across all source ranges and timeline positions.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

TrackType = Literal["video", "audio", "text"]
ClipType = Literal["video", "audio", "image", "text"]

MIN_PLAYBACK_SPEED = 0.25
MAX_PLAYBACK_SPEED = 4.0


class EDLEntry(BaseModel):
    """Validated Edit Decision List entry converted from a real Phase 4 EditingDecisionPlan."""

    edl_id: str
    source_media_id: str
    source_in_ms: int = Field(ge=0)
    source_out_ms: int = Field(gt=0)
    timeline_position_ms: int = Field(ge=0)
    track_id: str
    playback_speed: float = Field(default=1.0, ge=MIN_PLAYBACK_SPEED, le=MAX_PLAYBACK_SPEED)
    clip_type: ClipType = "video"
    effects: dict[str, Any] = Field(default_factory=dict)
    reference_profile_id: str | None = None
    decision_plan_id: str
    reason: str


class Track(BaseModel):
    id: str
    name: str = Field(..., min_length=1, max_length=80)
    track_type: TrackType
    order_index: int = Field(ge=0)
    visible: bool = True
    muted: bool = False
    solo: bool = False
    locked: bool = False
    allow_overlap: bool = False
    gain: float = Field(default=1.0, ge=0.0, le=2.0)
    category: str | None = None


class TimelineClip(BaseModel):
    id: str
    track_id: str
    media_asset_id: str
    clip_type: ClipType
    source_in_ms: int = Field(default=0, ge=0)
    source_out_ms: int = Field(gt=0)
    timeline_start_ms: int = Field(default=0, ge=0)
    duration_ms: int = Field(gt=0)
    playback_speed: float = Field(default=1.0, ge=MIN_PLAYBACK_SPEED, le=MAX_PLAYBACK_SPEED)
    label: str = ""
    effects: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def timeline_end_ms(self) -> int:
        return self.timeline_start_ms + self.duration_ms


class Timeline(BaseModel):
    timeline_id: str
    project_id: str
    version: int = Field(default=1, ge=1)
    history_cursor: int = Field(default=0, ge=0)
    tracks: list[Track] = Field(default_factory=list)
    clips: list[TimelineClip] = Field(default_factory=list)
    edl_entries: list[EDLEntry] = Field(default_factory=list)
    created_at: str
    updated_at: str


class TimelineHistoryEntry(BaseModel):
    seq_index: int
    operation: str
    created_at: str
    is_current: bool = False


class TimelineHistoryResponse(BaseModel):
    timeline_id: str
    project_id: str
    version: int
    history_cursor: int
    can_undo: bool
    can_redo: bool
    entries: list[TimelineHistoryEntry]


class TrackCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    track_type: TrackType
    order_index: int | None = Field(default=None, ge=0)
    visible: bool = True
    muted: bool = False
    solo: bool = False
    locked: bool = False
    allow_overlap: bool = False


class TrackUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    order_index: int | None = Field(default=None, ge=0)
    visible: bool | None = None
    muted: bool | None = None
    solo: bool | None = None
    locked: bool | None = None
    allow_overlap: bool | None = None
    gain: float | None = Field(default=None, ge=0.0, le=2.0)
    category: str | None = None


class ClipCreateRequest(BaseModel):
    track_id: str
    media_asset_id: str
    clip_type: ClipType | None = None
    source_in_ms: int = Field(default=0, ge=0)
    source_out_ms: int = Field(gt=0)
    timeline_start_ms: int = Field(default=0, ge=0)
    duration_ms: int | None = Field(default=None, gt=0)
    playback_speed: float = Field(default=1.0, ge=MIN_PLAYBACK_SPEED, le=MAX_PLAYBACK_SPEED)
    label: str = ""
    effects: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    expected_version: int | None = None


class ClipUpdateRequest(BaseModel):
    track_id: str | None = None
    source_in_ms: int | None = Field(default=None, ge=0)
    source_out_ms: int | None = Field(default=None, gt=0)
    timeline_start_ms: int | None = Field(default=None, ge=0)
    duration_ms: int | None = Field(default=None, gt=0)
    playback_speed: float | None = Field(default=None, ge=MIN_PLAYBACK_SPEED, le=MAX_PLAYBACK_SPEED)
    label: str | None = None
    effects: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None
    expected_version: int | None = None


class ClipSplitRequest(BaseModel):
    split_at_ms: int = Field(gt=0)
    expected_version: int | None = None


class TimelineReplaceRequest(BaseModel):
    tracks: list[Track]
    clips: list[TimelineClip] = Field(default_factory=list)
    edl_entries: list[EDLEntry] = Field(default_factory=list)
    expected_version: int | None = None
    operation_label: str = "replace_timeline"


class GenerateFromPlanRequest(BaseModel):
    plan_id: str
    clear_existing_clips: bool = True
    expected_version: int | None = None

