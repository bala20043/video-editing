"""Strict allowlisted tool registry for the FrameLab AI Editing Agent.

No arbitrary shell, Python execution, or unrestricted filesystem access is permitted.
Every tool calls existing backend services.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Type

from pydantic import BaseModel, Field

from app.agent.context_manager import load_project_context
from app.agent.models import ToolDefinition, ToolPermission
from app.db.database import get_conn
from app.engines.editing_decisions.decision_engine import generate_editing_plan, load_editing_plan
from app.engines.footage_intel.footage_analyzer import load_footage_profile, run_footage_analysis
from app.engines.footage_intel.video_probe import probe_raw_video
from app.engines.reference_intel.analyzer import run_reference_analysis
from app.engines.reference_intel.profile_builder import load_profile as load_reference_profile
from app.services.storage import resolve_stored_media
from app.utils.files import validate_uuid


# --- Strict Pydantic Input Schemas ---

class ListAssetsInput(BaseModel):
    project_id: str


class InspectVideoMetadataInput(BaseModel):
    project_id: str
    asset_id: str


class AnalyseRawFootageInput(BaseModel):
    project_id: str
    asset_ids: list[str] | None = None
    profile_name: str = ""


class GetFootageProfileInput(BaseModel):
    profile_id: str


class AnalyseReferenceVideoInput(BaseModel):
    project_id: str
    asset_ids: list[str] = Field(..., min_length=1, max_length=5)
    profile_name: str = ""


class GetReferenceProfileInput(BaseModel):
    profile_id: str


class GenerateEditingPlanInput(BaseModel):
    project_id: str
    user_instruction: str = Field(..., min_length=1, max_length=2000)
    footage_profile_id: str | None = None
    reference_profile_id: str | None = None
    title: str = ""


class ExplainEditingDecisionsInput(BaseModel):
    plan_id: str


@dataclass(frozen=True)
class RegisteredTool:
    name: str
    description: str
    permission: ToolPermission
    input_model: Type[BaseModel]
    output_schema: dict[str, Any]
    handler: Callable[[BaseModel, dict[str, Any]], dict[str, Any]]


def _handle_list_assets(args: ListAssetsInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    ctx = load_project_context(args.project_id)
    return {
        "project_id": args.project_id,
        "total_assets": len(ctx["all_assets"]),
        "raw_count": len(ctx["raw_assets"]),
        "reference_count": len(ctx["reference_assets"]),
        "audio_count": len(ctx["audio_assets"]),
        "image_count": len(ctx["image_assets"]),
        "raw_asset_ids": [a["id"] for a in ctx["raw_assets"]],
        "reference_asset_ids": [a["id"] for a in ctx["reference_assets"]],
        "footage_profile_ids": [p["id"] for p in ctx["footage_profiles"]],
        "reference_profile_ids": [p["id"] for p in ctx["reference_profiles"]],
        "summary": (
            f"Found {len(ctx['raw_assets'])} raw video(s), {len(ctx['reference_assets'])} reference video(s), "
            f"{len(ctx['audio_assets'])} audio file(s), and {len(ctx['image_assets'])} image(s)."
        ),
    }


def _handle_inspect_video_metadata(args: InspectVideoMetadataInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    pid = validate_uuid(args.project_id, "project_id")
    aid = validate_uuid(args.asset_id, "asset_id")
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, original_filename, storage_path, file_size FROM media_assets WHERE id = ? AND project_id = ?",
            (aid, pid),
        ).fetchone()
    if not row:
        raise ValueError(f"Asset '{aid}' not found in project.")
    meta = probe_raw_video(row["id"], row["original_filename"], resolve_stored_media(row["storage_path"]), int(row["file_size"]), compute_hash=False)
    data = meta.model_dump()
    data["summary"] = (
        f"'{meta.filename}': {meta.duration_sec}s, {meta.width}x{meta.height}, "
        f"{meta.fps} fps, audio={'yes' if meta.has_audio else 'no'}."
    )
    return data


def _handle_analyse_raw_footage(args: AnalyseRawFootageInput, exec_ctx: dict[str, Any]) -> dict[str, Any]:
    res = run_footage_analysis(
        job_id=exec_ctx["job_id"],
        project_id=args.project_id,
        asset_ids=args.asset_ids,
        profile_name=args.profile_name,
        progress_cb=exec_ctx.get("progress_cb"),
        cancel_check=exec_ctx.get("cancel_check"),
    )
    res["summary"] = (
        f"Analysed raw footage into profile '{res['profile_id']}' "
        f"({res['total_shots']} shot(s), {res['duplicate_count']} duplicate match(es))."
    )
    return res


def _handle_get_footage_profile(args: GetFootageProfileInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    prof = load_footage_profile(args.profile_id)
    if not prof:
        raise ValueError(f"Footage profile '{args.profile_id}' not found.")
    return {
        "profile_id": prof.profile_id,
        "profile_name": prof.profile_name,
        "total_shots": len(prof.shots),
        "duplicate_count": len(prof.duplicates),
        "overall_confidence": prof.confidence_scores.overall,
        "summary": f"Loaded footage profile '{prof.profile_name}' with {len(prof.shots)} shot(s).",
    }


def _handle_analyse_reference_video(args: AnalyseReferenceVideoInput, exec_ctx: dict[str, Any]) -> dict[str, Any]:
    res = run_reference_analysis(
        job_id=exec_ctx["job_id"],
        project_id=args.project_id,
        asset_ids=args.asset_ids,
        profile_name=args.profile_name,
        progress_cb=exec_ctx.get("progress_cb"),
        cancel_check=exec_ctx.get("cancel_check"),
    )
    res["summary"] = (
        f"Analysed reference video(s) into profile '{res['profile_id']}' "
        f"(pace='{res['editing_pace']}')."
    )
    return res


def _handle_get_reference_profile(args: GetReferenceProfileInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    prof = load_reference_profile(args.profile_id)
    if not prof:
        raise ValueError(f"Reference profile '{args.profile_id}' not found.")
    return {
        "profile_id": prof.profile_id,
        "profile_name": prof.profile_name,
        "editing_pace": prof.editing_pace.classification,
        "warm_cool_tendency": prof.colour_profile.warm_cool_tendency,
        "dominant_transition": prof.transition_profile.dominant_transition,
        "summary": (
            f"Loaded reference profile '{prof.profile_name}' "
            f"(pace={prof.editing_pace.classification}, tone={prof.colour_profile.warm_cool_tendency})."
        ),
    }


def _handle_generate_editing_plan(args: GenerateEditingPlanInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    plan = generate_editing_plan(
        project_id=args.project_id,
        user_instruction=args.user_instruction,
        footage_profile_id=args.footage_profile_id,
        reference_profile_id=args.reference_profile_id,
        title=args.title,
    )
    return {
        "plan_id": plan.plan_id,
        "title": plan.title,
        "editing_objective": plan.editing_objective,
        "selected_shot_count": len(plan.selected_shots),
        "rejected_shot_count": len(plan.rejected_shots),
        "approval_status": plan.approval_status,
        "estimated_total_duration_sec": plan.pacing_recommendation.estimated_total_duration_sec,
        "summary": (
            f"Generated '{plan.title}' (plan_id={plan.plan_id}): selected {len(plan.selected_shots)} shot(s), "
            f"rejected {len(plan.rejected_shots)} shot(s), status={plan.approval_status}."
        ),
    }


def _handle_explain_editing_decisions(args: ExplainEditingDecisionsInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    plan = load_editing_plan(args.plan_id)
    if not plan:
        raise ValueError(f"Editing decision plan '{args.plan_id}' not found.")
    return {
        "plan_id": plan.plan_id,
        "title": plan.title,
        "explanations": plan.decision_explanations,
        "warnings": plan.warnings,
        "summary": " ".join(plan.decision_explanations),
    }


TOOL_REGISTRY: dict[str, RegisteredTool] = {
    "list_project_assets": RegisteredTool(
        name="list_project_assets",
        description="List uploaded media assets and existing analysis profiles in a project.",
        permission="read_only",
        input_model=ListAssetsInput,
        output_schema={"type": "object", "properties": {"total_assets": {"type": "integer"}, "summary": {"type": "string"}}},
        handler=_handle_list_assets,  # type: ignore[arg-type]
    ),
    "inspect_video_metadata": RegisteredTool(
        name="inspect_video_metadata",
        description="Inspect a single video asset using FFprobe.",
        permission="read_only",
        input_model=InspectVideoMetadataInput,
        output_schema={"type": "object", "properties": {"duration_sec": {"type": "number"}, "summary": {"type": "string"}}},
        handler=_handle_inspect_video_metadata,  # type: ignore[arg-type]
    ),
    "analyse_raw_footage": RegisteredTool(
        name="analyse_raw_footage",
        description="Run the Raw Footage Intelligence Engine on uploaded raw videos.",
        permission="analysis",
        input_model=AnalyseRawFootageInput,
        output_schema={"type": "object", "properties": {"profile_id": {"type": "string"}, "total_shots": {"type": "integer"}}},
        handler=_handle_analyse_raw_footage,  # type: ignore[arg-type]
    ),
    "get_footage_profile": RegisteredTool(
        name="get_footage_profile",
        description="Load an existing FootageAnalysisProfile summary.",
        permission="read_only",
        input_model=GetFootageProfileInput,
        output_schema={"type": "object", "properties": {"profile_id": {"type": "string"}, "summary": {"type": "string"}}},
        handler=_handle_get_footage_profile,  # type: ignore[arg-type]
    ),
    "analyse_reference_video": RegisteredTool(
        name="analyse_reference_video",
        description="Run the Phase 3 Reference Video Intelligence Engine on reference videos.",
        permission="analysis",
        input_model=AnalyseReferenceVideoInput,
        output_schema={"type": "object", "properties": {"profile_id": {"type": "string"}, "editing_pace": {"type": "string"}}},
        handler=_handle_analyse_reference_video,  # type: ignore[arg-type]
    ),
    "get_reference_profile": RegisteredTool(
        name="get_reference_profile",
        description="Load an existing ReferenceStyleProfile summary.",
        permission="read_only",
        input_model=GetReferenceProfileInput,
        output_schema={"type": "object", "properties": {"profile_id": {"type": "string"}, "summary": {"type": "string"}}},
        handler=_handle_get_reference_profile,  # type: ignore[arg-type]
    ),
    "generate_editing_plan": RegisteredTool(
        name="generate_editing_plan",
        description="Generate an explainable EditingDecisionPlan (does not modify original media).",
        permission="plan_generation",
        input_model=GenerateEditingPlanInput,
        output_schema={"type": "object", "properties": {"plan_id": {"type": "string"}, "summary": {"type": "string"}}},
        handler=_handle_generate_editing_plan,  # type: ignore[arg-type]
    ),
    "explain_editing_decisions": RegisteredTool(
        name="explain_editing_decisions",
        description="Explain shot selections, rejections, pacing, and warnings for a generated EditingDecisionPlan.",
        permission="read_only",
        input_model=ExplainEditingDecisionsInput,
        output_schema={"type": "object", "properties": {"explanations": {"type": "array"}, "summary": {"type": "string"}}},
        handler=_handle_explain_editing_decisions,  # type: ignore[arg-type]
    ),
}


def list_tool_definitions() -> list[ToolDefinition]:
    return [
        ToolDefinition(
            name=t.name,
            description=t.description,
            permission=t.permission,
            input_schema=t.input_model.model_json_schema(),
            output_schema=t.output_schema,
        )
        for t in TOOL_REGISTRY.values()
    ]


def get_tool(tool_name: str) -> RegisteredTool:
    if tool_name not in TOOL_REGISTRY:
        raise ValueError(f"Tool '{tool_name}' is not registered in the allowlisted tool registry.")
    return TOOL_REGISTRY[tool_name]

