"""Pydantic v2 models for kinetic titles, lower thirds, motion graphics & subtitle overlays."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

OverlayType = Literal["title", "lower_third", "motion_graphic", "caption"]
AnimationPreset = Literal[
    "none",
    "fade_in",
    "fade_out",
    "fade_in_out",
    "slide_left",
    "slide_right",
    "slide_top",
    "slide_bottom",
    "scale_in",
    "zoom_in",
    "typewriter",
    "word_reveal",
    "letter_reveal",
    "underline",
    "kinetic",
    "expand_bg",
]
GraphicKind = Literal[
    "rect",
    "line",
    "circle",
    "progress_bar",
    "divider",
    "callout",
    "highlight",
    "counter",
]


class OverlayPosition(BaseModel):
    x_pct: float = Field(default=50.0, ge=0.0, le=100.0)
    y_pct: float = Field(default=50.0, ge=0.0, le=100.0)
    anchor: Literal["center", "top_left", "bottom_left", "bottom_center"] = "center"


class FontConfig(BaseModel):
    family: str = Field(default="Segoe UI", min_length=1, max_length=100)
    size_px: int = Field(default=52, ge=10, le=240)
    weight: int = Field(default=700, ge=100, le=900)
    letter_spacing_px: float = Field(default=0.0, ge=-10.0, le=40.0)
    line_height: float = Field(default=1.25, ge=0.8, le=3.0)
    align: Literal["left", "center", "right"] = "center"


class CaptionWord(BaseModel):
    text: str
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)


class CaptionCue(BaseModel):
    index: int = Field(ge=1)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    text: str
    words: list[CaptionWord] | None = None


class OverlaySpec(BaseModel):
    id: str
    project_id: str
    overlay_type: OverlayType = "title"
    template: str = "minimal_title"
    start_ms: int = Field(default=0, ge=0)
    duration_ms: int = Field(default=3000, gt=0, le=600_000)
    layer_index: int = Field(default=0, ge=0, le=100)
    position: OverlayPosition = Field(default_factory=OverlayPosition)
    width_pct: float = Field(default=80.0, gt=0.0, le=100.0)
    height_pct: float = Field(default=25.0, gt=0.0, le=100.0)
    opacity: float = Field(default=1.0, ge=0.0, le=1.0)
    animation_preset: AnimationPreset = "fade_in"
    entrance_animation: AnimationPreset = "fade_in"
    exit_animation: AnimationPreset = "fade_out"
    text: str = Field(default="", max_length=2000)
    subtitle_text: str | None = Field(default=None, max_length=500)
    organization: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    font: FontConfig = Field(default_factory=FontConfig)
    text_color: str = "#FFFFFF"
    accent_color: str = "#38BDF8"
    background_color: str = "#0F172A"
    background_opacity: float = Field(default=0.0, ge=0.0, le=1.0)
    outline_color: str | None = None
    shadow: bool = True
    graphic_kind: GraphicKind | None = None
    counter_from: float | None = None
    counter_to: float | None = None
    cues: list[CaptionCue] = Field(default_factory=list)
    style: dict[str, Any] = Field(default_factory=dict)
    created_at: str
    updated_at: str


class OverlayCreateRequest(BaseModel):
    overlay_type: OverlayType = "title"
    template: str = "minimal_title"
    start_ms: int = Field(default=0, ge=0)
    duration_ms: int = Field(default=3000, gt=0, le=600_000)
    layer_index: int = Field(default=0, ge=0, le=100)
    position: OverlayPosition | None = None
    width_pct: float | None = Field(default=None, gt=0.0, le=100.0)
    height_pct: float | None = Field(default=None, gt=0.0, le=100.0)
    opacity: float = Field(default=1.0, ge=0.0, le=1.0)
    animation_preset: AnimationPreset | None = None
    entrance_animation: AnimationPreset | None = None
    exit_animation: AnimationPreset | None = None
    text: str = Field(default="", max_length=2000)
    subtitle_text: str | None = Field(default=None, max_length=500)
    organization: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    font: FontConfig | None = None
    text_color: str | None = None
    accent_color: str | None = None
    background_color: str | None = None
    background_opacity: float | None = Field(default=None, ge=0.0, le=1.0)
    outline_color: str | None = None
    shadow: bool | None = None
    graphic_kind: GraphicKind | None = None
    counter_from: float | None = None
    counter_to: float | None = None
    cues: list[CaptionCue] = Field(default_factory=list)
    srt_text: str | None = None
    style: dict[str, Any] = Field(default_factory=dict)


class OverlayUpdateRequest(BaseModel):
    start_ms: int | None = Field(default=None, ge=0)
    duration_ms: int | None = Field(default=None, gt=0, le=600_000)
    layer_index: int | None = Field(default=None, ge=0, le=100)
    position: OverlayPosition | None = None
    width_pct: float | None = Field(default=None, gt=0.0, le=100.0)
    height_pct: float | None = Field(default=None, gt=0.0, le=100.0)
    opacity: float | None = Field(default=None, ge=0.0, le=1.0)
    animation_preset: AnimationPreset | None = None
    entrance_animation: AnimationPreset | None = None
    exit_animation: AnimationPreset | None = None
    text: str | None = Field(default=None, max_length=2000)
    subtitle_text: str | None = Field(default=None, max_length=500)
    font: FontConfig | None = None
    text_color: str | None = None
    accent_color: str | None = None
    background_color: str | None = None
    background_opacity: float | None = Field(default=None, ge=0.0, le=1.0)
    shadow: bool | None = None
    cues: list[CaptionCue] | None = None
    style: dict[str, Any] | None = None


class OverlayPreviewRequest(BaseModel):
    overlay_id: str | None = None
    width: int = Field(default=640, ge=160, le=1920)
    height: int = Field(default=360, ge=120, le=1080)
    fps: int = Field(default=24, ge=12, le=60)

