"""Pydantic v2 models for waveforms, volume automation keyframes & music ducking."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

AudioCategory = Literal["voice_over", "dialogue", "music", "sfx", "ambient"]


class VolumeKeyframe(BaseModel):
    time_ms: int = Field(ge=0)
    volume: float = Field(ge=0.0, le=2.0)


class WaveformResponse(BaseModel):
    asset_id: str
    bins: int
    duration_ms: int
    peaks: list[float]
    cached: bool = False


class DuckingRegion(BaseModel):
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)


class DuckingSettings(BaseModel):
    project_id: str
    enabled: bool = False
    duck_amount_db: float = Field(default=-10.0, ge=-30.0, le=0.0)
    attack_ms: int = Field(default=150, ge=10, le=2000)
    release_ms: int = Field(default=450, ge=50, le=4000)
    regions: list[DuckingRegion] = Field(default_factory=list)
    updated_at: str | None = None


class DuckingUpdateRequest(BaseModel):
    enabled: bool = False
    duck_amount_db: float = Field(default=-10.0, ge=-30.0, le=0.0)
    attack_ms: int = Field(default=150, ge=10, le=2000)
    release_ms: int = Field(default=450, ge=50, le=4000)
    regions: list[DuckingRegion] = Field(default_factory=list)


class ClipAutomationUpdateRequest(BaseModel):
    volume: float | None = Field(default=None, ge=0.0, le=2.0)
    audio_fade_in_ms: int | None = Field(default=None, ge=0, le=30_000)
    audio_fade_out_ms: int | None = Field(default=None, ge=0, le=30_000)
    volume_keyframes: list[VolumeKeyframe] | None = None

