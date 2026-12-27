"""Pydantic v2 models for the Reference Video Intelligence Engine."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

PaceClass = Literal["slow", "moderate", "fast", "very_fast"]
ColorTendency = Literal["warm", "cool", "neutral"]
TransitionType = Literal["hard_cut", "fade_in", "fade_out", "dissolve_candidate", "unknown"]


class PaceThresholds(BaseModel):
    """Configurable average-scene-duration thresholds (seconds) for pace classification."""

    very_fast_max_sec: float = Field(default=1.5, gt=0)
    fast_max_sec: float = Field(default=3.0, gt=0)
    moderate_max_sec: float = Field(default=6.0, gt=0)


class SourceVideoMetadata(BaseModel):
    asset_id: str
    filename: str
    duration_sec: float = 0.0
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    video_codec: str | None = None
    has_audio: bool = False
    audio_codec: str | None = None
    sample_rate: int | None = None
    channels: int | None = None
    file_size: int = 0


class SceneStatistics(BaseModel):
    cut_timestamps: list[float] = Field(default_factory=list)
    total_cuts: int = 0
    total_scenes: int = 0
    average_scene_duration_sec: float | None = None
    median_scene_duration_sec: float | None = None
    shortest_scene_duration_sec: float | None = None
    longest_scene_duration_sec: float | None = None
    cuts_per_minute: float = 0.0
    scene_detect_threshold: float = 10.0


class EditingPace(BaseModel):
    classification: PaceClass = "slow"
    cuts_per_minute: float = 0.0
    thresholds: PaceThresholds = Field(default_factory=PaceThresholds)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    notes: str = ""


class PaletteColor(BaseModel):
    hex: str
    rgb: list[int]
    share: float = Field(ge=0.0, le=1.0)


class ColorProfile(BaseModel):
    sampled_frame_count: int = 0
    dominant_palette: list[PaletteColor] = Field(default_factory=list)
    average_brightness: float | None = Field(default=None, ge=0.0, le=1.0)
    contrast_estimate: float | None = Field(default=None, ge=0.0, le=1.0)
    saturation_estimate: float | None = Field(default=None, ge=0.0, le=1.0)
    warm_cool_tendency: ColorTendency = "neutral"
    warmth_score: float = Field(default=0.0, ge=-1.0, le=1.0)
    shadow_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    highlight_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    shadow_mean_luma: float | None = Field(default=None, ge=0.0, le=1.0)
    highlight_mean_luma: float | None = Field(default=None, ge=0.0, le=1.0)


class TransitionCandidate(BaseModel):
    timestamp_sec: float
    transition_type: TransitionType = "unknown"
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    evidence: str = ""


class TransitionProfile(BaseModel):
    abrupt_cut_count: int = 0
    fade_in_detected: bool = False
    fade_out_detected: bool = False
    dissolve_candidate_count: int = 0
    unknown_count: int = 0
    dominant_transition: TransitionType = "unknown"
    candidates: list[TransitionCandidate] = Field(default_factory=list)
    notes: str = ""


class MotionSegment(BaseModel):
    start_sec: float
    end_sec: float
    mean_intensity: float = Field(ge=0.0, le=1.0)
    category: Literal["static", "low", "moderate", "high"]


class MotionProfile(BaseModel):
    sampled_pair_count: int = 0
    average_motion_intensity: float | None = Field(default=None, ge=0.0, le=1.0)
    peak_motion_intensity: float | None = Field(default=None, ge=0.0, le=1.0)
    static_section_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    high_motion_section_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    segments: list[MotionSegment] = Field(default_factory=list)
    notes: str = ""


class SilenceInterval(BaseModel):
    start_sec: float
    end_sec: float
    duration_sec: float


class AudioProfile(BaseModel):
    has_audio: bool = False
    audio_duration_sec: float | None = None
    integrated_loudness_lufs: float | None = None
    loudness_range_lu: float | None = None
    true_peak_dbfs: float | None = None
    rms_energy_mean: float | None = None
    rms_energy_peak: float | None = None
    silence_threshold_db: float = -35.0
    silence_intervals: list[SilenceInterval] = Field(default_factory=list)
    silence_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    estimated_bpm: float | None = None
    bpm_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    bpm_note: str = ""
    warnings: list[str] = Field(default_factory=list)


class CaptionProfile(BaseModel):
    text_presence_detected: bool = False
    text_presence_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    approx_location: Literal["top", "middle", "bottom", "mixed", "none"] = "none"
    caption_region_bbox_norm: dict[str, float] | None = None
    alignment_tendency: Literal["left", "center", "right", "unknown"] = "unknown"
    approx_text_color_hex: str | None = None
    background_contrast_ratio: float | None = None
    ocr_available: bool = False
    font_family_identified: str | None = None
    notes: str = (
        "Lightweight heuristic analysis only. Exact font-family identification and text "
        "transcription are unavailable because no OCR engine is enabled in Phase 3."
    )


class ConfidenceScores(BaseModel):
    scene_detection: float = Field(default=0.0, ge=0.0, le=1.0)
    color_analysis: float = Field(default=0.0, ge=0.0, le=1.0)
    transition_analysis: float = Field(default=0.0, ge=0.0, le=1.0)
    motion_analysis: float = Field(default=0.0, ge=0.0, le=1.0)
    audio_analysis: float = Field(default=0.0, ge=0.0, le=1.0)
    caption_analysis: float = Field(default=0.0, ge=0.0, le=1.0)
    overall: float = Field(default=0.0, ge=0.0, le=1.0)


class ReferenceStyleProfile(BaseModel):
    profile_id: str
    project_id: str
    profile_name: str
    source_asset_ids: list[str]
    video_metadata: list[SourceVideoMetadata] = Field(default_factory=list)
    scene_statistics: SceneStatistics = Field(default_factory=SceneStatistics)
    editing_pace: EditingPace = Field(default_factory=EditingPace)
    colour_profile: ColorProfile = Field(default_factory=ColorProfile)
    transition_profile: TransitionProfile = Field(default_factory=TransitionProfile)
    motion_profile: MotionProfile = Field(default_factory=MotionProfile)
    audio_profile: AudioProfile = Field(default_factory=AudioProfile)
    caption_profile: CaptionProfile = Field(default_factory=CaptionProfile)
    analysis_warnings: list[str] = Field(default_factory=list)
    confidence_scores: ConfidenceScores = Field(default_factory=ConfidenceScores)
    storage_path: str | None = None
    created_at: str
    updated_at: str
    engine_version: str = "3.0.0"


class ReferenceStyleProfilePatch(BaseModel):
    """Editable subset of ReferenceStyleProfile fields allowed via PATCH."""

    profile_name: str | None = Field(default=None, min_length=1, max_length=120)
    editing_pace: dict[str, Any] | None = None
    colour_profile: dict[str, Any] | None = None
    transition_profile: dict[str, Any] | None = None
    motion_profile: dict[str, Any] | None = None
    audio_profile: dict[str, Any] | None = None
    caption_profile: dict[str, Any] | None = None
    analysis_warnings: list[str] | None = None

