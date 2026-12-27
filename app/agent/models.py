"""Pydantic v2 models for the FrameLab AI Editing Agent."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ExecutionMode = Literal["rule_based", "cloud_llm"]
AgentRunStatus = Literal["queued", "running", "awaiting_approval", "completed", "failed", "cancelled"]
ToolPermission = Literal["read_only", "analysis", "plan_generation", "state_modifying", "destructive"]


class ParsedIntent(BaseModel):
    intent: Literal[
        "create_edit_plan",
        "analyse_raw_footage",
        "analyse_reference",
        "inspect_assets",
        "inspect_timeline",
        "generate_timeline",
        "explain_plan",
        "unsupported_destructive",
        "unknown",
    ]
    instruction: str
    editing_objective: str = "balanced"
    needs_raw_analysis: bool = False
    needs_reference_analysis: bool = False
    needs_plan: bool = False
    needs_explanation: bool = False
    execution_mode: ExecutionMode = "rule_based"
    notes: str = ""


class PlanStep(BaseModel):
    step_index: int
    tool_name: str
    description: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    permission: ToolPermission = "read_only"
    requires_approval: bool = False


class ToolDefinition(BaseModel):
    name: str
    description: str
    permission: ToolPermission
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]


class ToolExecutionRecord(BaseModel):
    id: str
    run_id: str
    tool_name: str
    description: str
    input_data: dict[str, Any] = Field(default_factory=dict)
    output_summary: str | None = None
    status: Literal["pending", "running", "completed", "failed", "skipped"]
    progress: int = 0
    error_message: str | None = None
    started_at: str | None = None
    completed_at: str | None = None
    created_at: str


class AgentActivityEvent(BaseModel):
    id: int
    run_id: str
    event_type: str
    stage: str
    message: str
    data: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class AgentRunResponse(BaseModel):
    id: str
    conversation_id: str
    project_id: str
    job_id: str | None = None
    instruction: str
    execution_mode: ExecutionMode = "rule_based"
    status: AgentRunStatus
    plan: list[dict[str, Any]] = Field(default_factory=list)
    result_summary: str | None = None
    approval_required: bool = False
    approval_status: str = "not_required"
    error_message: str | None = None
    tool_executions: list[ToolExecutionRecord] = Field(default_factory=list)
    created_at: str
    started_at: str | None = None
    completed_at: str | None = None
    updated_at: str


class AgentChatRequest(BaseModel):
    project_id: str
    instruction: str = Field(..., min_length=1, max_length=2000)
    conversation_id: str | None = None


class AgentApproveRequest(BaseModel):
    decision: Literal["approved", "rejected"] = "approved"
    note: str = Field(default="", max_length=500)

