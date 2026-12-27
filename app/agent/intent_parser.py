"""Lightweight deterministic intent parser with honest optional cloud-LLM hook.

Never exposes API keys and never claims to use an LLM when running in `rule_based` mode.
"""

from __future__ import annotations

import os

from app.agent.models import ExecutionMode, ParsedIntent
from app.engines.editing_decisions.decision_engine import parse_instruction_hints


def detect_execution_mode() -> ExecutionMode:
    """Return `cloud_llm` only if an explicit provider key AND flag are configured."""
    use_cloud = os.environ.get("FRAMELAB_ENABLE_CLOUD_LLM", "").strip().lower() in ("1", "true", "yes")
    has_key = bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENAI_API_KEY"))
    return "cloud_llm" if (use_cloud and has_key) else "rule_based"


def parse_intent(instruction: str) -> ParsedIntent:
    """Classify user editing instructions deterministically without requiring a local LLM."""
    text = (instruction or "").strip()
    low = text.lower()
    mode = detect_execution_mode()
    hints = parse_instruction_hints(text)

    # Guardrail against destructive or out-of-scope requests
    if any(k in low for k in ("delete all", "remove original", "rm -rf", "format disk", "overwrite original")):
        return ParsedIntent(
            intent="unsupported_destructive",
            instruction=text,
            execution_mode=mode,
            notes="Destructive filesystem operations on original media are blocked in Phase 4.",
        )

    if any(k in low for k in ("explain", "why did you", "reason for")):
        return ParsedIntent(
            intent="explain_plan",
            instruction=text,
            editing_objective=hints["objective"],
            needs_explanation=True,
            execution_mode=mode,
            notes="User asked to explain the current editing decision plan.",
        )

    if any(k in low for k in ("generate timeline", "build timeline", "apply plan", "plan to timeline", "populate timeline")):
        return ParsedIntent(
            intent="generate_timeline",
            instruction=text,
            editing_objective=hints["objective"],
            execution_mode=mode,
            notes="Timeline mutation requested from editing plan; requires explicit approval.",
        )

    if any(k in low for k in ("inspect timeline", "show timeline", "get timeline", "view timeline", "timeline status")):
        return ParsedIntent(
            intent="inspect_timeline",
            instruction=text,
            execution_mode=mode,
            notes="Read-only timeline inspection requested.",
        )

    if any(k in low for k in ("list asset", "what video", "what file", "show media", "inspect asset", "metadata")):
        return ParsedIntent(
            intent="inspect_assets",
            instruction=text,
            execution_mode=mode,
            notes="Read-only project asset inspection requested.",
        )

    if ("analyse reference" in low or "analyze reference" in low or "check reference" in low) and not any(
        k in low for k in ("edit", "plan", "create", "make")
    ):
        return ParsedIntent(
            intent="analyse_reference",
            instruction=text,
            needs_reference_analysis=True,
            execution_mode=mode,
            notes="Reference video analysis requested.",
        )

    if ("analyse footage" in low or "analyze footage" in low or "analyse raw" in low or "analyze raw" in low) and not any(
        k in low for k in ("edit", "plan", "create", "make")
    ):
        return ParsedIntent(
            intent="analyse_raw_footage",
            instruction=text,
            needs_raw_analysis=True,
            execution_mode=mode,
            notes="Raw footage intelligence analysis requested.",
        )

    if any(
        k in low
        for k in (
            "edit", "plan", "cinematic", "fast", "documentary", "silence", "silent",
            "opening", "best shot", "colour", "color", "reference", "create", "make",
        )
    ):
        return ParsedIntent(
            intent="create_edit_plan",
            instruction=text,
            editing_objective=hints["objective"],
            needs_raw_analysis=True,
            needs_reference_analysis="reference" in low,
            needs_plan=True,
            needs_explanation=True,
            execution_mode=mode,
            notes="Multi-step editing plan workflow selected.",
        )

    return ParsedIntent(
        intent="unknown",
        instruction=text,
        execution_mode=mode,
        notes="Instruction did not match a specific Phase 4 editing task; inspecting project context.",
    )

