"""Pydantic v2 models for the Raw Footage Intelligence Engine."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class RawVideoMetadata(BaseModel):
    asset_id: str
    filename: str
    duration_sec: float = 0.0
    width: int | None = None
    height: int | None = None
    aspect_ratio: str | None = None
    rotation: int = 0
    fps: float | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    has_audio: bool = False
    sample_rate: int | None = None
    channels: int | None = None
    file_size: int = 0
    sha256: str | None = None


class ShotInfo(BaseModel):
    shot_id: str
    asset_id: str
    index: int
    start_sec: float
    end_sec: float
    duration_sec: float
    length_category: Literal["short", "medium", "long"] = "medium"
    motion_category: Literal["static", "low", "moderate", "high", "unknown"] = "unknown"
    possible_camera_movement: Literal["static", "possible_movement", "uncertain"] = "uncertain"
    brightness: float | None = Field(default=None, ge=0.0, le=1.0)
    contrast: float | None = Field(default=None, ge=0.0, le=1.0)
    blur_score: float | None = Field(default=None, ge=0.0)
    quality_flag: Literal["good", "acceptable", "poor", "uncertain"] = "uncertain"
    issues: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


class FootageSceneSummary(BaseModel):
    asset_id: str
    total_cuts: int = 0
    total_shots: int = 0
    cut_timestamps: list[float] = Field(default_factory=list)
    average_shot_duration_sec: float | None = None
    shortest_shot_duration_sec: float | None = None
    longest_shot_duration_sec: float | None = None
    notes: str = ""


class TimeInterval(BaseModel):
    start_sec: float
    end_sec: float
    duration_sec: float


class QualityAnalysis(BaseModel):
    asset_id: str
    sampled_frame_count: int = 0
    average_brightness: float | None = Field(default=None, ge=0.0, le=1.0)
    average_contrast: float | None = Field(default=None, ge=0.0, le=1.0)
    blur_variance_mean: float | None = None
    blur_warning: bool = False
    possible_overexposure: bool = False
    possible_underexposure: bool = False
    exposure_issue_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    black_intervals: list[TimeInterval] = Field(default_factory=list)
    frozen_intervals: list[TimeInterval] = Field(default_factory=list)
    stability_score: float | None = Field(default=None, ge=0.0, le=1.0)
    overall_quality: Literal["good", "acceptable", "poor", "uncertain"] = "uncertain"
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    notes: str = (
        "Lightweight heuristic analysis using FFmpeg blackdetect/freezedetect and sampled low-res "
        "luminance/Laplacian variance. Not a substitute for professional colorist/optical-flow QC."
    )


class FootageAudioAnalysis(BaseModel):
    asset_id: str
    has_audio: bool = False
    audio_duration_sec: float | None = None
    integrated_loudness_lufs: float | None = None
    true_peak_dbfs: float | None = None
    clipping_detected: bool = False
    rms_energy_mean: float | None = None
    rms_energy_peak: float | None = None
    noise_floor_indicator: Literal["low", "moderate", "high", "unknown"] = "unknown"
    silence_intervals: list[TimeInterval] = Field(default_factory=list)
    silence_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    speech_activity_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    speech_transcription_enabled: bool = False
    speech_note: str = "Automatic Whisper transcription is disabled by default to preserve RAM."
    warnings: list[str] = Field(default_factory=list)


class DuplicateMatch(BaseModel):
    asset_id_a: str
    asset_id_b: str
    match_type: Literal["exact_duplicate", "near_duplicate"]
    similarity: float = Field(ge=0.0, le=1.0)
    note: str = ""


class FootageConfidenceScores(BaseModel):
    metadata: float = Field(default=1.0, ge=0.0, le=1.0)
    scene_analysis: float = Field(default=0.0, ge=0.0, le=1.0)
    quality_analysis: float = Field(default=0.0, ge=0.0, le=1.0)
    audio_analysis: float = Field(default=0.0, ge=0.0, le=1.0)
    duplicate_detection: float = Field(default=0.0, ge=0.0, le=1.0)
    overall: float = Field(default=0.0, ge=0.0, le=1.0)


class FootageAnalysisProfile(BaseModel):
    profile_id: str
    project_id: str
    profile_name: str
    source_asset_ids: list[str]
    video_metadata: list[RawVideoMetadata] = Field(default_factory=list)
    scene_summaries: list[FootageSceneSummary] = Field(default_factory=list)
    shots: list[ShotInfo] = Field(default_factory=list)
    quality_analyses: list[QualityAnalysis] = Field(default_factory=list)
    audio_analyses: list[FootageAudioAnalysis] = Field(default_factory=list)
    duplicates: list[DuplicateMatch] = Field(default_factory=list)
    analysis_warnings: list[str] = Field(default_factory=list)
    confidence_scores: FootageConfidenceScores = Field(default_factory=FootageConfidenceScores)
    storage_path: str | None = None
    engine_version: str = "4.0.0"
    created_at: str
    updated_at: str

