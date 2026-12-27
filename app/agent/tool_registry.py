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
from app.engines.audio.ducking import save_ducking_settings
from app.engines.audio.models import DuckingUpdateRequest
from app.engines.overlays.models import OverlayCreateRequest, OverlayUpdateRequest
from app.engines.overlays.overlay_store import create_overlay, delete_overlay, update_overlay
from app.engines.quality_assurance.qa_manager import load_qa_report, run_export_qa
from app.engines.rendering.models import resolve_render_profile
from app.engines.rendering.render_manager import create_render_record, get_render_by_job
from app.engines.timeline.models import ClipSplitRequest, ClipUpdateRequest, TrackUpdateRequest
from app.engines.timeline.timeline_manager import (
    generate_from_plan_op,
    get_timeline as tm_get_timeline,
    split_clip_op,
    update_clip_op,
    update_track_op,
)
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


class GetTimelineInput(BaseModel):
    project_id: str


class GenerateTimelineFromPlanInput(BaseModel):
    project_id: str
    plan_id: str
    clear_existing_clips: bool = True


class ProposeClipMoveInput(BaseModel):
    project_id: str
    clip_id: str
    timeline_start_ms: int = Field(ge=0)
    track_id: str | None = None


class ProposeClipTrimInput(BaseModel):
    project_id: str
    clip_id: str
    source_in_ms: int = Field(ge=0)
    source_out_ms: int = Field(gt=0)


class ProposeClipSplitInput(BaseModel):
    project_id: str
    clip_id: str
    split_at_ms: int = Field(gt=0)


class ProposeTrackChangeInput(BaseModel):
    project_id: str
    track_id: str
    name: str | None = None
    muted: bool | None = None
    solo: bool | None = None
    locked: bool | None = None
    visible: bool | None = None
    order_index: int | None = Field(default=None, ge=0)


class RenderStartInput(BaseModel):
    project_id: str
    preset: str = "standard"
    output_name: str | None = None


class RenderJobLookupInput(BaseModel):
    job_id: str


class CreateOverlayToolInput(BaseModel):
    project_id: str
    template: str = "minimal_title"
    text: str = ""
    subtitle_text: str | None = None
    start_ms: int = Field(default=0, ge=0)
    duration_ms: int = Field(default=3000, gt=0)
    srt_text: str | None = None
    graphic_kind: str | None = None


class UpdateOverlayToolInput(BaseModel):
    project_id: str
    overlay_id: str
    text: str | None = None
    start_ms: int | None = Field(default=None, ge=0)
    duration_ms: int | None = Field(default=None, gt=0)


class RemoveOverlayToolInput(BaseModel):
    project_id: str
    overlay_id: str


class PreviewOverlayToolInput(BaseModel):
    project_id: str
    overlay_id: str | None = None


class RunExportQAInput(BaseModel):
    project_id: str
    export_id: str


class QAReportLookupInput(BaseModel):
    report_id: str


class ConfigureDuckingInput(BaseModel):
    project_id: str
    enabled: bool = True
    duck_amount_db: float = Field(default=-10.0, ge=-30.0, le=0.0)
    attack_ms: int = Field(default=150, ge=10, le=2000)
    release_ms: int = Field(default=450, ge=50, le=4000)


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


def _handle_get_timeline(args: GetTimelineInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    tl = tm_get_timeline(args.project_id)
    total_ms = max((c.timeline_end_ms for c in tl.clips), default=0)
    return {
        "timeline_id": tl.timeline_id,
        "version": tl.version,
        "track_count": len(tl.tracks),
        "clip_count": len(tl.clips),
        "edl_count": len(tl.edl_entries),
        "duration_ms": total_ms,
        "summary": (
            f"Timeline v{tl.version}: {len(tl.tracks)} track(s), {len(tl.clips)} clip(s), "
            f"total duration {total_ms} ms."
        ),
    }


def _handle_generate_timeline_from_plan(args: GenerateTimelineFromPlanInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    tl = generate_from_plan_op(
        project_id=args.project_id,
        plan_id=args.plan_id,
        clear_existing_clips=args.clear_existing_clips,
    )
    return {
        "timeline_id": tl.timeline_id,
        "version": tl.version,
        "clip_count": len(tl.clips),
        "edl_count": len(tl.edl_entries),
        "summary": f"Generated timeline v{tl.version} with {len(tl.clips)} clip(s) from plan '{args.plan_id}'.",
    }


def _handle_propose_clip_move(args: ProposeClipMoveInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    tl, clip = update_clip_op(
        args.project_id,
        args.clip_id,
        ClipUpdateRequest(timeline_start_ms=args.timeline_start_ms, track_id=args.track_id),
    )
    return {
        "timeline_version": tl.version,
        "clip_id": clip.id,
        "timeline_start_ms": clip.timeline_start_ms,
        "track_id": clip.track_id,
        "summary": f"Moved clip '{clip.id}' to {clip.timeline_start_ms} ms on track '{clip.track_id}'.",
    }


def _handle_propose_clip_trim(args: ProposeClipTrimInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    tl, clip = update_clip_op(
        args.project_id,
        args.clip_id,
        ClipUpdateRequest(source_in_ms=args.source_in_ms, source_out_ms=args.source_out_ms),
    )
    return {
        "timeline_version": tl.version,
        "clip_id": clip.id,
        "source_in_ms": clip.source_in_ms,
        "source_out_ms": clip.source_out_ms,
        "duration_ms": clip.duration_ms,
        "summary": f"Trimmed clip '{clip.id}' to [{clip.source_in_ms}, {clip.source_out_ms}] ms.",
    }


def _handle_propose_clip_split(args: ProposeClipSplitInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    tl, left, right = split_clip_op(
        args.project_id, args.clip_id, ClipSplitRequest(split_at_ms=args.split_at_ms)
    )
    return {
        "timeline_version": tl.version,
        "left_clip_id": left.id,
        "right_clip_id": right.id,
        "split_at_ms": args.split_at_ms,
        "summary": f"Split clip '{args.clip_id}' at {args.split_at_ms} ms into '{left.id}' and '{right.id}'.",
    }


def _handle_propose_track_change(args: ProposeTrackChangeInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    tl, track = update_track_op(
        args.project_id,
        args.track_id,
        TrackUpdateRequest(
            name=args.name,
            muted=args.muted,
            solo=args.solo,
            locked=args.locked,
            visible=args.visible,
            order_index=args.order_index,
        ),
    )
    return {
        "timeline_version": tl.version,
        "track_id": track.id,
        "summary": f"Updated track '{track.name}' ({track.id}) settings.",
    }


def _handle_render_preview(args: RenderStartInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    from app.queue import worker

    tl = tm_get_timeline(args.project_id)
    if not tl.clips:
        raise ValueError("Cannot render an empty timeline.")
    prof = resolve_render_profile("preview")
    job = worker.enqueue_job(args.project_id, "render_video", {"profile": prof.model_dump(), "output_name": args.output_name})
    rec = create_render_record(job["id"], args.project_id, tl.version, prof)
    return {"job_id": job["id"], "render_id": rec.id, "summary": f"Queued preview render job '{job['id']}'."}


def _handle_start_video_export(args: RenderStartInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    from app.queue import worker

    tl = tm_get_timeline(args.project_id)
    if not tl.clips:
        raise ValueError("Cannot render an empty timeline.")
    prof = resolve_render_profile(args.preset)  # type: ignore[arg-type]
    job = worker.enqueue_job(args.project_id, "render_video", {"profile": prof.model_dump(), "output_name": args.output_name})
    rec = create_render_record(job["id"], args.project_id, tl.version, prof)
    return {"job_id": job["id"], "render_id": rec.id, "summary": f"Queued '{prof.preset}' export job '{job['id']}'."}


def _handle_get_render_status(args: RenderJobLookupInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    from app.queue import worker

    job = worker.get_job(args.job_id)
    if not job:
        raise ValueError(f"Render job '{args.job_id}' not found.")
    return {"job_id": job["id"], "status": job["status"], "progress": job["progress"], "stage": job["stage"], "summary": f"Render '{job['id']}': {job['status']} ({job['progress']}%, {job['stage']})."}


def _handle_cancel_render(args: RenderJobLookupInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    from app.queue import worker

    job = worker.cancel_job(args.job_id)
    if not job:
        raise ValueError(f"Render job '{args.job_id}' not found.")
    return {"job_id": job["id"], "status": job["status"], "summary": f"Cancellation requested for render '{job['id']}'."}


def _handle_inspect_render_output(args: RenderJobLookupInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    rec = get_render_by_job(args.job_id)
    if not rec:
        raise ValueError(f"Render output for job '{args.job_id}' not found.")
    return {"render_id": rec.id, "status": rec.status, "output_filename": rec.output_filename, "file_size": rec.file_size, "duration_ms": rec.duration_ms, "summary": f"Render '{rec.id}': status={rec.status}, file={rec.output_filename}, {rec.file_size} bytes."}


def _handle_create_overlay(args: CreateOverlayToolInput, overlay_type: str, default_tpl: str) -> dict[str, Any]:
    spec = create_overlay(
        args.project_id,
        OverlayCreateRequest(
            overlay_type=overlay_type,  # type: ignore[arg-type]
            template=args.template or default_tpl,
            text=args.text,
            subtitle_text=args.subtitle_text,
            start_ms=args.start_ms,
            duration_ms=args.duration_ms,
            srt_text=args.srt_text,
            graphic_kind=args.graphic_kind,  # type: ignore[arg-type]
        ),
    )
    return {"overlay_id": spec.id, "overlay_type": spec.overlay_type, "summary": f"Created {overlay_type} overlay '{spec.id}'."}


def _handle_update_overlay(args: UpdateOverlayToolInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    spec = update_overlay(
        args.project_id,
        args.overlay_id,
        OverlayUpdateRequest(text=args.text, start_ms=args.start_ms, duration_ms=args.duration_ms),
    )
    if not spec:
        raise ValueError(f"Overlay '{args.overlay_id}' not found.")
    return {"overlay_id": spec.id, "summary": f"Updated overlay '{spec.id}'."}


def _handle_remove_overlay(args: RemoveOverlayToolInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    ok = delete_overlay(args.project_id, args.overlay_id)
    if not ok:
        raise ValueError(f"Overlay '{args.overlay_id}' not found.")
    return {"deleted": True, "overlay_id": args.overlay_id, "summary": f"Removed overlay '{args.overlay_id}'."}


def _handle_preview_overlay(args: PreviewOverlayToolInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    from app.queue import worker

    job = worker.enqueue_job(args.project_id, "overlay_preview", {"overlay_id": args.overlay_id, "width": 640, "height": 360, "fps": 24})
    return {"job_id": job["id"], "summary": f"Queued overlay preview job '{job['id']}'."}


def _handle_run_export_qa(args: RunExportQAInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    rep = run_export_qa(args.project_id, args.export_id)
    return {
        "report_id": rep.report_id,
        "overall_status": rep.overall_status,
        "overall_score": rep.overall_score,
        "summary": rep.summary,
    }


def _handle_get_qa_report(args: QAReportLookupInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    rep = load_qa_report(args.report_id)
    if not rep:
        raise ValueError(f"QA report '{args.report_id}' not found.")
    return {
        "report_id": rep.report_id,
        "overall_status": rep.overall_status,
        "overall_score": rep.overall_score,
        "finding_count": len(rep.findings),
        "summary": rep.summary,
    }


def _handle_rerun_qa(args: QAReportLookupInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    rep = load_qa_report(args.report_id)
    if not rep:
        raise ValueError(f"QA report '{args.report_id}' not found.")
    new_rep = run_export_qa(rep.project_id, rep.export_id)
    return {
        "report_id": new_rep.report_id,
        "overall_status": new_rep.overall_status,
        "overall_score": new_rep.overall_score,
        "summary": new_rep.summary,
    }


def _handle_list_audio_assets(args: ListAssetsInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    ctx = load_project_context(args.project_id)
    audio_assets = ctx["audio_assets"]
    return {
        "audio_count": len(audio_assets),
        "audio_asset_ids": [a["id"] for a in audio_assets],
        "summary": f"Found {len(audio_assets)} audio asset(s) in project.",
    }


def _handle_configure_ducking(args: ConfigureDuckingInput, _ctx: dict[str, Any]) -> dict[str, Any]:
    saved = save_ducking_settings(
        args.project_id,
        DuckingUpdateRequest(
            enabled=args.enabled,
            duck_amount_db=args.duck_amount_db,
            attack_ms=args.attack_ms,
            release_ms=args.release_ms,
        ),
    )
    return {
        "enabled": saved.enabled,
        "duck_amount_db": saved.duck_amount_db,
        "summary": f"Updated background music ducking: enabled={saved.enabled}, {saved.duck_amount_db} dB.",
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
    "get_timeline": RegisteredTool(
        name="get_timeline",
        description="Load the current multitrack timeline summary.",
        permission="read_only",
        input_model=GetTimelineInput,
        output_schema={"type": "object", "properties": {"timeline_id": {"type": "string"}, "summary": {"type": "string"}}},
        handler=_handle_get_timeline,  # type: ignore[arg-type]
    ),
    "inspect_timeline": RegisteredTool(
        name="inspect_timeline",
        description="Inspect tracks, clip counts, EDL entries, and total duration on the timeline.",
        permission="read_only",
        input_model=GetTimelineInput,
        output_schema={"type": "object", "properties": {"clip_count": {"type": "integer"}, "summary": {"type": "string"}}},
        handler=_handle_get_timeline,  # type: ignore[arg-type]
    ),
    "generate_timeline_from_editing_plan": RegisteredTool(
        name="generate_timeline_from_editing_plan",
        description="Convert a validated Phase 4 EditingDecisionPlan into an editable multitrack timeline (requires approval).",
        permission="state_modifying",
        input_model=GenerateTimelineFromPlanInput,
        output_schema={"type": "object", "properties": {"timeline_id": {"type": "string"}, "clip_count": {"type": "integer"}}},
        handler=_handle_generate_timeline_from_plan,  # type: ignore[arg-type]
    ),
    "propose_clip_move": RegisteredTool(
        name="propose_clip_move",
        description="Move a timeline clip to a new start position or track (requires approval).",
        permission="state_modifying",
        input_model=ProposeClipMoveInput,
        output_schema={"type": "object", "properties": {"clip_id": {"type": "string"}, "summary": {"type": "string"}}},
        handler=_handle_propose_clip_move,  # type: ignore[arg-type]
    ),
    "propose_clip_trim": RegisteredTool(
        name="propose_clip_trim",
        description="Trim a timeline clip source in/out range in milliseconds (requires approval).",
        permission="state_modifying",
        input_model=ProposeClipTrimInput,
        output_schema={"type": "object", "properties": {"clip_id": {"type": "string"}, "summary": {"type": "string"}}},
        handler=_handle_propose_clip_trim,  # type: ignore[arg-type]
    ),
    "propose_clip_split": RegisteredTool(
        name="propose_clip_split",
        description="Split a timeline clip at an absolute timeline timestamp in milliseconds (requires approval).",
        permission="state_modifying",
        input_model=ProposeClipSplitInput,
        output_schema={"type": "object", "properties": {"left_clip_id": {"type": "string"}, "right_clip_id": {"type": "string"}}},
        handler=_handle_propose_clip_split,  # type: ignore[arg-type]
    ),
    "propose_track_change": RegisteredTool(
        name="propose_track_change",
        description="Update track metadata, mute/solo/visibility/lock, or order (requires approval).",
        permission="state_modifying",
        input_model=ProposeTrackChangeInput,
        output_schema={"type": "object", "properties": {"track_id": {"type": "string"}, "summary": {"type": "string"}}},
        handler=_handle_propose_track_change,  # type: ignore[arg-type]
    ),
    "render_preview": RegisteredTool(
        name="render_preview",
        description="Queue a low-resolution CPU preview render of the current timeline (requires approval).",
        permission="state_modifying",
        input_model=RenderStartInput,
        output_schema={"type": "object", "properties": {"job_id": {"type": "string"}, "summary": {"type": "string"}}},
        handler=_handle_render_preview,  # type: ignore[arg-type]
    ),
    "start_video_export": RegisteredTool(
        name="start_video_export",
        description="Queue a final MP4 export render of the current timeline (requires approval).",
        permission="state_modifying",
        input_model=RenderStartInput,
        output_schema={"type": "object", "properties": {"job_id": {"type": "string"}, "summary": {"type": "string"}}},
        handler=_handle_start_video_export,  # type: ignore[arg-type]
    ),
    "get_render_status": RegisteredTool(
        name="get_render_status",
        description="Check current status of a render job.",
        permission="read_only",
        input_model=RenderJobLookupInput,
        output_schema={"type": "object", "properties": {"status": {"type": "string"}, "progress": {"type": "integer"}}},
        handler=_handle_get_render_status,  # type: ignore[arg-type]
    ),
    "get_render_progress": RegisteredTool(
        name="get_render_progress",
        description="Check current progress percentage and stage of a render job.",
        permission="read_only",
        input_model=RenderJobLookupInput,
        output_schema={"type": "object", "properties": {"progress": {"type": "integer"}, "stage": {"type": "string"}}},
        handler=_handle_get_render_status,  # type: ignore[arg-type]
    ),
    "cancel_render": RegisteredTool(
        name="cancel_render",
        description="Request cancellation of a queued or running render job (requires approval).",
        permission="state_modifying",
        input_model=RenderJobLookupInput,
        output_schema={"type": "object", "properties": {"status": {"type": "string"}, "summary": {"type": "string"}}},
        handler=_handle_cancel_render,  # type: ignore[arg-type]
    ),
    "inspect_render_output": RegisteredTool(
        name="inspect_render_output",
        description="Inspect persisted render output metadata and validation report.",
        permission="read_only",
        input_model=RenderJobLookupInput,
        output_schema={"type": "object", "properties": {"output_filename": {"type": "string"}, "file_size": {"type": "integer"}}},
        handler=_handle_inspect_render_output,  # type: ignore[arg-type]
    ),
    "create_title_overlay": RegisteredTool(
        name="create_title_overlay",
        description="Create an animated title overlay (requires approval).",
        permission="state_modifying",
        input_model=CreateOverlayToolInput,
        output_schema={"type": "object", "properties": {"overlay_id": {"type": "string"}}},
        handler=lambda a, _c: _handle_create_overlay(a, "title", "minimal_title"),  # type: ignore[arg-type]
    ),
    "create_lower_third": RegisteredTool(
        name="create_lower_third",
        description="Create an animated lower-third overlay (requires approval).",
        permission="state_modifying",
        input_model=CreateOverlayToolInput,
        output_schema={"type": "object", "properties": {"overlay_id": {"type": "string"}}},
        handler=lambda a, _c: _handle_create_overlay(a, "lower_third", "lower_third"),  # type: ignore[arg-type]
    ),
    "create_motion_graphic": RegisteredTool(
        name="create_motion_graphic",
        description="Create an animated motion graphic overlay (requires approval).",
        permission="state_modifying",
        input_model=CreateOverlayToolInput,
        output_schema={"type": "object", "properties": {"overlay_id": {"type": "string"}}},
        handler=lambda a, _c: _handle_create_overlay(a, "motion_graphic", "section_transition"),  # type: ignore[arg-type]
    ),
    "create_caption_overlay": RegisteredTool(
        name="create_caption_overlay",
        description="Create a caption/subtitle overlay from SRT or text (requires approval).",
        permission="state_modifying",
        input_model=CreateOverlayToolInput,
        output_schema={"type": "object", "properties": {"overlay_id": {"type": "string"}}},
        handler=lambda a, _c: _handle_create_overlay(a, "caption", "subtitle_style"),  # type: ignore[arg-type]
    ),
    "update_overlay": RegisteredTool(
        name="update_overlay",
        description="Update an existing overlay specification (requires approval).",
        permission="state_modifying",
        input_model=UpdateOverlayToolInput,
        output_schema={"type": "object", "properties": {"overlay_id": {"type": "string"}}},
        handler=_handle_update_overlay,  # type: ignore[arg-type]
    ),
    "remove_overlay": RegisteredTool(
        name="remove_overlay",
        description="Delete an overlay specification from the project (requires approval).",
        permission="state_modifying",
        input_model=RemoveOverlayToolInput,
        output_schema={"type": "object", "properties": {"deleted": {"type": "boolean"}}},
        handler=_handle_remove_overlay,  # type: ignore[arg-type]
    ),
    "preview_overlay": RegisteredTool(
        name="preview_overlay",
        description="Queue a low-resolution preview render for an overlay (requires approval).",
        permission="state_modifying",
        input_model=PreviewOverlayToolInput,
        output_schema={"type": "object", "properties": {"job_id": {"type": "string"}}},
        handler=_handle_preview_overlay,  # type: ignore[arg-type]
    ),
    "run_export_quality_check": RegisteredTool(
        name="run_export_quality_check",
        description="Run the Phase 8 Quality Assurance Engine on a rendered export.",
        permission="analysis",
        input_model=RunExportQAInput,
        output_schema={"type": "object", "properties": {"report_id": {"type": "string"}, "overall_status": {"type": "string"}}},
        handler=_handle_run_export_qa,  # type: ignore[arg-type]
    ),
    "get_qa_report": RegisteredTool(
        name="get_qa_report",
        description="Read a persisted QA report summary.",
        permission="read_only",
        input_model=QAReportLookupInput,
        output_schema={"type": "object", "properties": {"overall_status": {"type": "string"}, "overall_score": {"type": "number"}}},
        handler=_handle_get_qa_report,  # type: ignore[arg-type]
    ),
    "inspect_qa_findings": RegisteredTool(
        name="inspect_qa_findings",
        description="Read findings from a persisted QA report.",
        permission="read_only",
        input_model=QAReportLookupInput,
        output_schema={"type": "object", "properties": {"finding_count": {"type": "integer"}}},
        handler=_handle_get_qa_report,  # type: ignore[arg-type]
    ),
    "explain_quality_issue": RegisteredTool(
        name="explain_quality_issue",
        description="Explain quality findings and recommended actions from a QA report.",
        permission="read_only",
        input_model=QAReportLookupInput,
        output_schema={"type": "object", "properties": {"summary": {"type": "string"}}},
        handler=_handle_get_qa_report,  # type: ignore[arg-type]
    ),
    "rerun_qa_check": RegisteredTool(
        name="rerun_qa_check",
        description="Rerun QA checks for an existing report's export.",
        permission="analysis",
        input_model=QAReportLookupInput,
        output_schema={"type": "object", "properties": {"report_id": {"type": "string"}}},
        handler=_handle_rerun_qa,  # type: ignore[arg-type]
    ),
    "list_audio_assets": RegisteredTool(
        name="list_audio_assets",
        description="List imported audio assets in a project.",
        permission="read_only",
        input_model=ListAssetsInput,
        output_schema={"type": "object", "properties": {"audio_count": {"type": "integer"}}},
        handler=_handle_list_audio_assets,  # type: ignore[arg-type]
    ),
    "configure_music_ducking": RegisteredTool(
        name="configure_music_ducking",
        description="Configure background music ducking settings (requires approval).",
        permission="state_modifying",
        input_model=ConfigureDuckingInput,
        output_schema={"type": "object", "properties": {"enabled": {"type": "boolean"}}},
        handler=_handle_configure_ducking,  # type: ignore[arg-type]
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

