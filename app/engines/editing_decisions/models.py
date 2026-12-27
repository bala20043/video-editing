"""Pydantic v2 models for the AI Editing Decision Engine."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

EditingStyleObjective = Literal[
    "cinematic",
    "fast_paced",
    "documentary",
    "balanced",
    "cleanup",
    "reference_matched",
]


class SelectedShotDecision(BaseModel):
    order_index: int
    shot_id: str
    asset_id: str
    source_start_sec: float
    source_end_sec: float
    suggested_duration_sec: float
    story_role: Literal["opening", "body", "transition", "ending"] = "body"
    quality_flag: str = "uncertain"
    score: float = Field(ge=0.0, le=1.0)
    reason: str
    suggested_transition_in: str = "hard_cut"
    uncertain: bool = False


class RejectedShotDecision(BaseModel):
    shot_id: str
    asset_id: str
    reason: str
    issues: list[str] = Field(default_factory=list)


class PacingRecommendation(BaseModel):
    target_pace: Literal["slow", "moderate", "fast", "very_fast"] = "moderate"
    target_avg_shot_sec: float | None = None
    estimated_total_duration_sec: float = 0.0
    rationale: str = ""


class AudioRecommendation(BaseModel):
    target_loudness_lufs: float | None = None
    remove_silence_recommended: bool = False
    silence_intervals_flagged: int = 0
    clipping_warning: bool = False
    music_bpm_target: float | None = None
    notes: list[str] = Field(default_factory=list)


class ReferenceMatchResult(BaseModel):
    reference_profile_used: bool = False
    reference_profile_id: str | None = None
    colour_direction: str = "none"
    pace_direction: str = "none"
    transition_direction: str = "none"
    audio_direction: str = "none"
    notes: list[str] = Field(default_factory=list)


class DecisionConfidence(BaseModel):
    shot_selection: float = Field(default=0.0, ge=0.0, le=1.0)
    pacing: float = Field(default=0.0, ge=0.0, le=1.0)
    style_matching: float = Field(default=0.0, ge=0.0, le=1.0)
    overall: float = Field(default=0.0, ge=0.0, le=1.0)


class EditingDecisionPlan(BaseModel):
    plan_id: str
    project_id: str
    title: str
    source_footage_ids: list[str] = Field(default_factory=list)
    reference_profile_ids: list[str] = Field(default_factory=list)
    user_instruction: str
    editing_objective: EditingStyleObjective = "balanced"
    selected_shots: list[SelectedShotDecision] = Field(default_factory=list)
    rejected_shots: list[RejectedShotDecision] = Field(default_factory=list)
    suggested_shot_order: list[str] = Field(default_factory=list)
    pacing_recommendation: PacingRecommendation = Field(default_factory=PacingRecommendation)
    audio_recommendation: AudioRecommendation = Field(default_factory=AudioRecommendation)
    style_matching: ReferenceMatchResult = Field(default_factory=ReferenceMatchResult)
    warnings: list[str] = Field(default_factory=list)
    confidence_scores: DecisionConfidence = Field(default_factory=DecisionConfidence)
    decision_explanations: list[str] = Field(default_factory=list)
    approval_status: Literal["pending", "approved", "rejected"] = "pending"
    storage_path: str | None = None
    engine_version: str = "4.0.0"
    created_at: str
    updated_at: str

