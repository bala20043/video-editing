"""Pydantic v2 models for QA findings, category scores, thresholds & QA reports."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Severity = Literal["info", "warning", "error"]
QAStatus = Literal["passed", "passed_with_warnings", "failed", "inconclusive"]
QACategory = Literal[
    "video_integrity",
    "visual_quality",
    "audio_quality",
    "synchronization",
    "export_configuration",
    "overlay_integrity",
]


class QAThresholds(BaseModel):
    black_min_duration_sec: float = Field(default=0.5, ge=0.1)
    black_pix_th: float = Field(default=0.08, ge=0.01, le=0.5)
    freeze_min_duration_sec: float = Field(default=1.5, ge=0.2)
    silence_min_duration_sec: float = Field(default=1.5, ge=0.2)
    silence_threshold_db: float = Field(default=-40.0, le=-10.0)
    av_sync_tolerance_ms: int = Field(default=250, ge=20)
    duration_tolerance_ms: int = Field(default=350, ge=50)
    fps_tolerance: float = Field(default=0.5, ge=0.05)


class QAFinding(BaseModel):
    id: str
    category: QACategory
    severity: Severity
    code: str
    message: str
    start_ms: int | None = None
    end_ms: int | None = None
    recommended_action: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class CategoryScore(BaseModel):
    category: QACategory
    score: float | None = Field(default=None, ge=0.0, le=100.0)
    weight: float = Field(default=1.0, gt=0.0)
    status: Literal["scored", "skipped", "inconclusive"] = "scored"
    explanation: str = ""


class QAReport(BaseModel):
    report_id: str
    project_id: str
    render_job_id: str
    export_id: str
    file_path: str
    file_size_bytes: int = 0
    analysis_timestamp: str
    tool_versions: dict[str, str] = Field(default_factory=dict)
    overall_status: QAStatus
    overall_score: float | None = Field(default=None, ge=0.0, le=100.0)
    category_scores: list[CategoryScore] = Field(default_factory=list)
    findings: list[QAFinding] = Field(default_factory=list)
    checks_performed: list[str] = Field(default_factory=list)
    checks_skipped: list[str] = Field(default_factory=list)
    checks_inconclusive: list[str] = Field(default_factory=list)
    summary: str = ""
    processing_duration_ms: int = 0
    engine_version: str = "8.0.0"

