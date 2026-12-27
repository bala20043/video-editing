"""Dynamic rule-based execution planner driven by actual project context."""

from __future__ import annotations

from typing import Any

from app.agent.approval_manager import requires_approval
from app.agent.models import ParsedIntent, PlanStep


def build_execution_plan(
    intent: ParsedIntent,
    context: dict[str, Any],
) -> list[PlanStep]:
    """Generate a dynamic multi-step PlanStep list based on real project assets & profiles."""
    pid = context["project"]["id"]
    raw_assets = context["raw_assets"]
    ref_assets = context["reference_assets"]
    footage_profiles = context["footage_profiles"]
    ref_profiles = context["reference_profiles"]
    editing_plans = context["editing_plans"]

    if intent.intent == "unsupported_destructive":
        return []

    steps: list[PlanStep] = []
    idx = 1

    # Always inspect project assets first
    steps.append(
        PlanStep(
            step_index=idx,
            tool_name="list_project_assets",
            description="Inspect project assets and existing profiles.",
            arguments={"project_id": pid},
            permission="read_only",
            requires_approval=requires_approval("read_only"),
        )
    )
    idx += 1

    if intent.intent == "inspect_assets":
        if raw_assets:
            steps.append(
                PlanStep(
                    step_index=idx,
                    tool_name="inspect_video_metadata",
                    description=f"Inspect metadata for '{raw_assets[0]['original_filename']}'.",
                    arguments={"project_id": pid, "asset_id": raw_assets[0]["id"]},
                    permission="read_only",
                    requires_approval=False,
                )
            )
        return steps

    if intent.intent == "inspect_timeline":
        steps.append(
            PlanStep(
                step_index=idx,
                tool_name="inspect_timeline",
                description="Inspect current multitrack timeline tracks, clips, and duration.",
                arguments={"project_id": pid},
                permission="read_only",
                requires_approval=False,
            )
        )
        return steps

    if intent.intent == "generate_timeline":
        if editing_plans:
            steps.append(
                PlanStep(
                    step_index=idx,
                    tool_name="generate_timeline_from_editing_plan",
                    description=f"Populate timeline from editing plan '{editing_plans[0]['title']}'.",
                    arguments={"project_id": pid, "plan_id": editing_plans[0]["id"], "clear_existing_clips": True},
                    permission="state_modifying",
                    requires_approval=True,
                )
            )
        return steps

    if intent.intent == "explain_plan":
        if editing_plans:
            steps.append(
                PlanStep(
                    step_index=idx,
                    tool_name="explain_editing_decisions",
                    description=f"Explain editing plan '{editing_plans[0]['title']}'.",
                    arguments={"plan_id": editing_plans[0]["id"]},
                    permission="read_only",
                    requires_approval=False,
                )
            )
        return steps

    if intent.intent == "analyse_reference":
        if ref_assets:
            target_ids = [a["id"] for a in ref_assets[:5]]
            target_set = set(target_ids)
            matching_profile = next(
                (p for p in ref_profiles if set(p.get("source_asset_ids") or []) == target_set),
                None,
            )
            if matching_profile:
                steps.append(
                    PlanStep(
                        step_index=idx,
                        tool_name="get_reference_profile",
                        description=f"Load existing reference profile '{matching_profile['profile_name']}' for uploaded reference video(s).",
                        arguments={"profile_id": matching_profile["id"]},
                        permission="read_only",
                        requires_approval=False,
                    )
                )
            else:
                steps.append(
                    PlanStep(
                        step_index=idx,
                        tool_name="analyse_reference_video",
                        description=f"Analyse {len(target_ids)} uploaded reference video(s).",
                        arguments={"project_id": pid, "asset_ids": target_ids},
                        permission="analysis",
                        requires_approval=False,
                    )
                )
        return steps

    if intent.intent == "analyse_raw_footage":
        if raw_assets:
            steps.append(
                PlanStep(
                    step_index=idx,
                    tool_name="analyse_raw_footage",
                    description=f"Analyse {len(raw_assets)} uploaded raw video(s).",
                    arguments={"project_id": pid, "asset_ids": [a["id"] for a in raw_assets]},
                    permission="analysis",
                    requires_approval=False,
                )
            )
        return steps

    if intent.intent == "create_edit_plan":
        # Analyse reference video if uploaded and no profile exists yet
        if ref_assets and not ref_profiles and intent.needs_reference_analysis:
            steps.append(
                PlanStep(
                    step_index=idx,
                    tool_name="analyse_reference_video",
                    description="Analyse uploaded reference video(s) to extract style profile.",
                    arguments={"project_id": pid, "asset_ids": [a["id"] for a in ref_assets[:5]]},
                    permission="analysis",
                    requires_approval=False,
                )
            )
            idx += 1
        elif ref_profiles:
            steps.append(
                PlanStep(
                    step_index=idx,
                    tool_name="get_reference_profile",
                    description="Inspect latest saved reference style profile.",
                    arguments={"profile_id": ref_profiles[0]["id"]},
                    permission="read_only",
                    requires_approval=False,
                )
            )
            idx += 1

        # Analyse raw footage if uploaded and no valid profile exists yet
        if raw_assets and not footage_profiles:
            steps.append(
                PlanStep(
                    step_index=idx,
                    tool_name="analyse_raw_footage",
                    description="Analyse raw footage for shots, quality, audio & duplicates.",
                    arguments={"project_id": pid, "asset_ids": [a["id"] for a in raw_assets]},
                    permission="analysis",
                    requires_approval=False,
                )
            )
            idx += 1
        elif footage_profiles:
            steps.append(
                PlanStep(
                    step_index=idx,
                    tool_name="get_footage_profile",
                    description="Inspect latest saved raw footage analysis profile.",
                    arguments={"profile_id": footage_profiles[0]["id"]},
                    permission="read_only",
                    requires_approval=False,
                )
            )
            idx += 1

        if raw_assets or footage_profiles:
            steps.append(
                PlanStep(
                    step_index=idx,
                    tool_name="generate_editing_plan",
                    description="Generate explainable EditingDecisionPlan from project profiles.",
                    arguments={
                        "project_id": pid,
                        "user_instruction": intent.instruction,
                    },
                    permission="plan_generation",
                    requires_approval=False,
                )
            )
            idx += 1
            steps.append(
                PlanStep(
                    step_index=idx,
                    tool_name="explain_editing_decisions",
                    description="Summarize selected shots, rejections, and pacing rationale.",
                    arguments={"plan_id": "__FROM_PREVIOUS_PLAN__"},
                    permission="read_only",
                    requires_approval=False,
                )
            )

    return steps

