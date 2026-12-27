"""AI Editing Decision Engine orchestrator & persistence."""

from __future__ import annotations

import json
import uuid
from typing import Any

from app import config
from app.db.database import get_conn, utc_now
from app.engines.editing_decisions import ENGINE_VERSION
from app.engines.editing_decisions.audio_decisions import recommend_audio
from app.engines.editing_decisions.decision_explainer import build_explanations
from app.engines.editing_decisions.models import (
    DecisionConfidence,
    EditingDecisionPlan,
    EditingStyleObjective,
)
from app.engines.editing_decisions.pacing_engine import recommend_pacing
from app.engines.editing_decisions.reference_matcher import match_reference_style
from app.engines.editing_decisions.shot_selector import select_and_reject_shots
from app.engines.editing_decisions.story_structure import structure_shots
from app.engines.footage_intel.footage_analyzer import load_footage_profile
from app.engines.footage_intel.models import FootageAnalysisProfile
from app.engines.reference_intel.models import ReferenceStyleProfile
from app.engines.reference_intel.profile_builder import load_profile as load_reference_profile
from app.utils.files import ensure_within, validate_uuid


def parse_instruction_hints(instruction: str) -> dict[str, Any]:
    """Deterministic keyword parser converting editing instructions to structured hints."""
    low = (instruction or "").lower()
    objective: EditingStyleObjective = "balanced"
    if any(k in low for k in ("cinematic", "film", "movie", "dramatic")):
        objective = "cinematic"
    elif any(k in low for k in ("fast", "quick", "energetic", "reel", "shorts", "tiktok", "snappy")):
        objective = "fast_paced"
    elif any(k in low for k in ("documentary", "interview", "storytelling", "explainer")):
        objective = "documentary"
    elif any(k in low for k in ("silent", "silence", "pause", "cleanup", "clean up")):
        objective = "cleanup"
    elif any(k in low for k in ("reference", "match", "same style", "colour style", "color style")):
        objective = "reference_matched"

    return {
        "objective": objective,
        "remove_silence": any(k in low for k in ("silent", "silence", "pause", "dead air")),
        "use_reference_color": any(k in low for k in ("colour", "color", "grade", "grading", "tone")),
        "engaging_opening": any(k in low for k in ("opening", "hook", "intro", "more interesting")),
        "best_shots_first": any(k in low for k in ("best shots first", "best first", "top shots")),
    }


def save_editing_plan(plan: EditingDecisionPlan) -> EditingDecisionPlan:
    pid = validate_uuid(plan.project_id, "project_id")
    plan_id = validate_uuid(plan.plan_id, "plan_id")
    dest_dir = ensure_within(config.PROJECTS_ROOT, config.PROJECTS_ROOT / pid / "editing_plans")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = ensure_within(dest_dir, dest_dir / f"{plan_id}.json")
    rel_path = dest.relative_to(config.DATA_ROOT).as_posix()

    stored = plan.model_copy(update={"storage_path": rel_path})
    payload_str = json.dumps(stored.model_dump(), indent=2)
    dest.write_text(payload_str, encoding="utf-8")

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO editing_plans (id, project_id, title, source_footage_ids_json, reference_profile_ids_json, storage_path, plan_json, approval_status, engine_version, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              title = excluded.title,
              storage_path = excluded.storage_path,
              plan_json = excluded.plan_json,
              approval_status = excluded.approval_status,
              updated_at = excluded.updated_at
            """,
            (
                plan_id,
                pid,
                stored.title,
                json.dumps(stored.source_footage_ids),
                json.dumps(stored.reference_profile_ids),
                rel_path,
                payload_str,
                stored.approval_status,
                stored.engine_version,
                stored.created_at,
                stored.updated_at,
            ),
        )
    return stored


def load_editing_plan(plan_id: str) -> EditingDecisionPlan | None:
    pl_id = validate_uuid(plan_id, "plan_id")
    with get_conn() as conn:
        row = conn.execute("SELECT plan_json FROM editing_plans WHERE id = ?", (pl_id,)).fetchone()
    if not row:
        return None
    return EditingDecisionPlan.model_validate(json.loads(row["plan_json"]))


def list_editing_plans(project_id: str | None = None, limit: int = 50) -> list[EditingDecisionPlan]:
    bounded = max(1, min(200, int(limit)))
    with get_conn() as conn:
        if project_id:
            pid = validate_uuid(project_id, "project_id")
            rows = conn.execute(
                "SELECT plan_json FROM editing_plans WHERE project_id = ? ORDER BY updated_at DESC LIMIT ?",
                (pid, bounded),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT plan_json FROM editing_plans ORDER BY updated_at DESC LIMIT ?",
                (bounded,),
            ).fetchall()
    return [EditingDecisionPlan.model_validate(json.loads(r["plan_json"])) for r in rows]


def generate_editing_plan(
    project_id: str,
    user_instruction: str,
    footage_profile_id: str | None = None,
    reference_profile_id: str | None = None,
    title: str = "",
) -> EditingDecisionPlan:
    """Build a persisted EditingDecisionPlan from actual footage & reference profiles."""
    pid = validate_uuid(project_id, "project_id")
    warnings: list[str] = []

    with get_conn() as conn:
        proj = conn.execute("SELECT id FROM projects WHERE id = ?", (pid,)).fetchone()
        if not proj:
            raise ValueError("Project not found.")

    footage_profile: FootageAnalysisProfile | None = None
    if footage_profile_id:
        footage_profile = load_footage_profile(footage_profile_id)
        if not footage_profile or footage_profile.project_id != pid:
            raise ValueError("Footage analysis profile not found in project.")
    else:
        with get_conn() as conn:
            row = conn.execute(
                "SELECT id FROM footage_profiles WHERE project_id = ? ORDER BY updated_at DESC LIMIT 1",
                (pid,),
            ).fetchone()
        if row:
            footage_profile = load_footage_profile(row["id"])

    if not footage_profile:
        raise ValueError("No footage analysis profile exists for this project. Analyse raw footage first.")

    ref_profile: ReferenceStyleProfile | None = None
    if reference_profile_id:
        ref_profile = load_reference_profile(reference_profile_id)
        if not ref_profile or ref_profile.project_id != pid:
            raise ValueError("Reference style profile not found in project.")
    else:
        with get_conn() as conn:
            row = conn.execute(
                "SELECT id FROM reference_profiles WHERE project_id = ? ORDER BY updated_at DESC LIMIT 1",
                (pid,),
            ).fetchone()
        if row:
            ref_profile = load_reference_profile(row["id"])

    if not ref_profile:
        warnings.append("No reference style profile found; decisions generated without reference matching.")

    hints = parse_instruction_hints(user_instruction)
    objective: EditingStyleObjective = hints["objective"]
    pacing = recommend_pacing(objective, ref_profile)
    style_match = match_reference_style(ref_profile, use_reference_color=hints["use_reference_color"])
    dominant_tr = ref_profile.transition_profile.dominant_transition if ref_profile else "hard_cut"
    if dominant_tr == "unknown":
        dominant_tr = "hard_cut"

    scored, rejected = select_and_reject_shots(
        footage_profile, objective=objective, prefer_best_first=hints["best_shots_first"]
    )
    selected_decisions, total_dur = structure_shots(
        scored,
        pacing=pacing,
        dominant_transition=dominant_tr,
        engaging_opening=hints["engaging_opening"],
    )
    pacing.estimated_total_duration_sec = total_dur

    if any(s.uncertain for s in selected_decisions):
        warnings.append("One or more selected shots have uncertain quality metrics; review before approval.")
    if not selected_decisions:
        warnings.append("No suitable shots remained after quality/duplicate filtering.")

    audio_rec = recommend_audio(
        footage_profile, ref_profile, remove_silence_requested=hints["remove_silence"]
    )

    shot_conf = round(sum(s.score for s in selected_decisions) / len(selected_decisions), 3) if selected_decisions else 0.0
    pace_conf = 0.8 if ref_profile else 0.65
    style_conf = ref_profile.confidence_scores.overall if ref_profile else 0.0
    active_c = [shot_conf, pace_conf] + ([style_conf] if ref_profile else [])
    conf = DecisionConfidence(
        shot_selection=shot_conf,
        pacing=pace_conf,
        style_matching=style_conf,
        overall=round(sum(active_c) / len(active_c), 3),
    )

    now = utc_now()
    plan_title = (title or "").strip() or f"{objective.replace('_', ' ').title()} Edit Plan"
    plan = EditingDecisionPlan(
        plan_id=str(uuid.uuid4()),
        project_id=pid,
        title=plan_title,
        source_footage_ids=list(footage_profile.source_asset_ids),
        reference_profile_ids=[ref_profile.profile_id] if ref_profile else [],
        user_instruction=user_instruction.strip(),
        editing_objective=objective,
        selected_shots=selected_decisions,
        rejected_shots=rejected,
        suggested_shot_order=[s.shot_id for s in selected_decisions],
        pacing_recommendation=pacing,
        audio_recommendation=audio_rec,
        style_matching=style_match,
        warnings=warnings,
        confidence_scores=conf,
        approval_status="pending",
        engine_version=ENGINE_VERSION,
        created_at=now,
        updated_at=now,
    )
    plan.decision_explanations = build_explanations(plan)

    # Also reflect the latest plan summary inside projects.edit_plan_json for Phase 2 Home/Workspace compatibility
    saved = save_editing_plan(plan)
    with get_conn() as conn:
        conn.execute(
            "UPDATE projects SET edit_plan_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(saved.model_dump()), utc_now(), pid),
        )
    return saved

