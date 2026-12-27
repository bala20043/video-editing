"""Antigravity-style FrameLab Agent Orchestrator."""

from __future__ import annotations

import json
from typing import Any, Callable

from app.agent.approval_manager import plan_requires_approval
from app.agent.context_manager import load_project_context
from app.agent.event_manager import record_event
from app.agent.intent_parser import parse_intent
from app.agent.planner import build_execution_plan
from app.agent.response_generator import build_agent_summary, format_reference_analysis_report
from app.agent.tool_executor import execute_registered_tool
from app.db.database import get_conn, utc_now
from app.engines.reference_intel.profile_builder import load_profile as load_reference_profile

ProgressCallback = Callable[[int, str, str], None]
CancelCheck = Callable[[], bool]


def _update_run(run_id: str, **fields: Any) -> None:
    if not fields:
        return
    fields["updated_at"] = utc_now()
    cols = ", ".join(f"{k} = ?" for k in fields)
    vals = [*fields.values(), run_id]
    with get_conn() as conn:
        conn.execute(f"UPDATE agent_runs SET {cols} WHERE id = ?", vals)


def run_agent_orchestrator(
    run_id: str,
    job_id: str,
    project_id: str,
    instruction: str,
    progress_cb: ProgressCallback | None = None,
    cancel_check: CancelCheck | None = None,
) -> dict[str, Any]:
    """Execute one FrameLab Agent run end-to-end with real tools & activity events."""
    cancelled = cancel_check or (lambda: False)
    jcb = progress_cb or (lambda _p, _s, _m: None)

    started = utc_now()
    _update_run(run_id, status="running", started_at=started)
    record_event(run_id, "stage", "understanding_instruction", f"Understanding instruction: {instruction}")
    jcb(5, "understanding_instruction", "Understanding user instruction.")

    intent = parse_intent(instruction)
    _update_run(run_id, execution_mode=intent.execution_mode)

    if intent.intent == "unsupported_destructive":
        msg = "Refused: destructive operations on original footage are disabled in Phase 4."
        _update_run(
            run_id,
            status="completed",
            result_summary=msg,
            approval_required=0,
            approval_status="not_required",
            completed_at=utc_now(),
        )
        record_event(run_id, "warning", "completed", msg)
        return {"run_id": run_id, "execution_mode": intent.execution_mode, "summary": msg, "placeholder": False}

    record_event(run_id, "stage", "inspecting_project", "Inspecting project context and available media.")
    jcb(15, "inspecting_project", "Inspecting project context.")
    context = load_project_context(project_id)

    record_event(run_id, "stage", "preparing_plan", "Building dynamic execution plan.")
    jcb(22, "preparing_plan", "Preparing execution plan.")
    steps = build_execution_plan(intent, context)
    _update_run(run_id, plan_json=json.dumps([s.model_dump() for s in steps]))

    if plan_requires_approval([s.permission for s in steps]):
        msg = "Plan requires explicit user approval before modifying project state."
        _update_run(run_id, status="awaiting_approval", approval_required=1, approval_status="pending", result_summary=msg)
        record_event(run_id, "approval_required", "awaiting_approval", msg)
        return {"run_id": run_id, "status": "awaiting_approval", "summary": msg, "placeholder": False}

    step_outputs: list[tuple[str, dict[str, Any]]] = []
    last_plan_id: str | None = None
    last_footage_profile_id: str | None = None
    last_ref_profile_id: str | None = None
    warnings: list[str] = []

    if not steps:
        warnings.append("No executable tools matched the current project state or instruction.")

    total = max(1, len(steps))
    for i, step in enumerate(steps):
        if cancelled():
            _update_run(run_id, status="cancelled", error_message="Cancelled by user.", completed_at=utc_now())
            record_event(run_id, "cancelled", "cancelled", "Agent run cancelled by user.")
            raise InterruptedError("Agent run cancelled by user.")

        args = dict(step.arguments)
        # Dynamic wiring from previous step outputs
        if step.tool_name == "generate_editing_plan":
            if last_footage_profile_id and not args.get("footage_profile_id"):
                args["footage_profile_id"] = last_footage_profile_id
            if last_ref_profile_id and not args.get("reference_profile_id"):
                args["reference_profile_id"] = last_ref_profile_id
        if step.tool_name == "explain_editing_decisions" and args.get("plan_id") == "__FROM_PREVIOUS_PLAN__":
            if not last_plan_id:
                continue
            args["plan_id"] = last_plan_id

        pct = min(92, 25 + int((i / total) * 65))
        record_event(
            run_id,
            "tool_started",
            step.tool_name,
            f"Executing tool '{step.tool_name}': {step.description}",
            {"step_index": step.step_index},
        )
        jcb(pct, step.tool_name, step.description)

        exec_id, out = execute_registered_tool(
            run_id=run_id,
            tool_name=step.tool_name,
            description=step.description,
            raw_arguments=args,
            exec_ctx={"job_id": job_id, "progress_cb": jcb, "cancel_check": cancelled},
        )
        step_outputs.append((step.tool_name, out))

        if step.tool_name == "analyse_raw_footage":
            last_footage_profile_id = out.get("profile_id")
        elif step.tool_name in ("analyse_reference_video", "get_reference_profile"):
            last_ref_profile_id = out.get("profile_id")
        elif step.tool_name == "generate_editing_plan":
            last_plan_id = out.get("plan_id")

        record_event(
            run_id,
            "tool_completed",
            step.tool_name,
            str(out.get("summary") or f"Completed {step.tool_name}."),
            {"tool_execution_id": exec_id, "plan_id": last_plan_id},
        )

    reference_report: str | None = None
    if intent.intent == "analyse_reference":
        if last_ref_profile_id:
            ref_prof = load_reference_profile(last_ref_profile_id)
            if ref_prof:
                reference_report = format_reference_analysis_report(ref_prof)
        elif not context["reference_assets"]:
            warnings.append(
                "No reference video is uploaded in this project. "
                "Please upload a reference video on the Reference screen, then ask me to analyse it again."
            )
    elif intent.intent == "create_edit_plan" and not last_plan_id:
        warnings.append("No editing plan was generated because the project has no uploaded raw footage or footage profile.")

    summary = build_agent_summary(
        instruction,
        intent.execution_mode,
        step_outputs,
        warnings=warnings,
        reference_report=reference_report,
    )
    completed_at = utc_now()
    _update_run(
        run_id,
        status="completed",
        result_summary=summary,
        approval_required=0,
        approval_status="not_required",
        completed_at=completed_at,
    )
    record_event(run_id, "completed", "completed", "Agent run completed successfully.", {"plan_id": last_plan_id})
    jcb(100, "completed", "Agent run completed.")

    return {
        "placeholder": False,
        "run_id": run_id,
        "execution_mode": intent.execution_mode,
        "plan_id": last_plan_id,
        "footage_profile_id": last_footage_profile_id,
        "reference_profile_id": last_ref_profile_id,
        "summary": summary,
    }

