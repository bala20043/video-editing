"""Lightweight deterministic intent parser with honest optional cloud-LLM hook.

Never exposes API keys and never claims to use an LLM when running in `rule_based` mode.
"""

from __future__ import annotations

import os
import re

from app.agent.models import ExecutionMode, ParsedIntent
from app.engines.editing_decisions.decision_engine import parse_instruction_hints

_ANALYSIS_VERB_RE = re.compile(
    r"\b("
    r"analy[sz]e|analy[sz]ing|analysis|study|studying|inspect|inspecting|"
    r"understand|review|reviewing|summari[sz]e|summary|check|describe|"
    r"tell me about|tell me how|what is inside|how .+ edited|explain .+ editing style|"
    r"explain .+ style|explain how .+ edited"
    r")\b",
    re.IGNORECASE,
)

_REF_SUBJECT_RE = re.compile(r"\b(reference|references|ref video|ref clip)\b", re.IGNORECASE)
_RAW_SUBJECT_RE = re.compile(r"\b(raw footage|raw videos?|raw clips?|uploaded footage|my footage|footage|clips)\b", re.IGNORECASE)

# Explicit editing, matching, timeline-generation, or plan-creation actions (not nouns like "editing style" or "is edited")
_EDIT_OR_MATCH_ACTION_RE = re.compile(
    r"\b("
    r"match\b.+\b(reference|style)|"
    r"(create|generate|build|make|prepare|produce)\b.{0,40}\b(edit|editing plan|edit plan|plan|timeline|cut|video)|"
    r"edit\s+(my|the|these|this)\s+(raw|footage|video|videos|clip|clips)|"
    r"like\s+(the|this)\s+reference|"
    r"using\s+(the|this)\s+reference(\s+style)?|"
    r"apply\s+(the|this)\s+reference(\s+style)?|"
    r"select\s+(the\s+)?best\s+shots?"
    r")\b",
    re.IGNORECASE,
)

_EXPLAIN_PLAN_RE = re.compile(
    r"\b("
    r"why did you|reason for|"
    r"explain\s+(the\s+)?(current\s+)?(editing\s+)?(plan|decision|decisions|cuts|selection|rejections?)"
    r")\b",
    re.IGNORECASE,
)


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

    has_ref = bool(_REF_SUBJECT_RE.search(text))
    has_raw = bool(_RAW_SUBJECT_RE.search(text))
    has_analysis = bool(_ANALYSIS_VERB_RE.search(text))
    has_edit_or_match = bool(_EDIT_OR_MATCH_ACTION_RE.search(text))

    # Intent C: Explicit reference matching, combined analysis+plan, or editing-plan creation
    if has_edit_or_match:
        return ParsedIntent(
            intent="create_edit_plan",
            instruction=text,
            editing_objective=hints["objective"],
            needs_raw_analysis=True,
            needs_reference_analysis=has_ref,
            needs_plan=True,
            needs_explanation=True,
            execution_mode=mode,
            notes="Multi-step editing plan / reference-matching workflow selected.",
        )

    # Explain existing editing plan/decisions (must NOT steal "explain its editing style" on a reference video)
    if _EXPLAIN_PLAN_RE.search(text):
        return ParsedIntent(
            intent="explain_plan",
            instruction=text,
            editing_objective=hints["objective"],
            needs_explanation=True,
            execution_mode=mode,
            notes="User asked to explain the current editing decision plan.",
        )

    # Intent A: Reference-only analysis (higher priority than generic asset/plan fallbacks)
    if has_ref and has_analysis and not has_raw:
        return ParsedIntent(
            intent="analyse_reference",
            instruction=text,
            needs_reference_analysis=True,
            needs_raw_analysis=False,
            needs_plan=False,
            needs_explanation=False,
            execution_mode=mode,
            notes="Reference-only video analysis requested.",
        )

    # Intent B: Raw-footage-only analysis
    if has_raw and has_analysis and not has_ref:
        return ParsedIntent(
            intent="analyse_raw_footage",
            instruction=text,
            needs_raw_analysis=True,
            needs_reference_analysis=False,
            needs_plan=False,
            needs_explanation=False,
            execution_mode=mode,
            notes="Raw-footage-only intelligence analysis requested.",
        )

    if any(k in low for k in ("list asset", "what video", "what file", "show media", "inspect asset", "metadata")):
        return ParsedIntent(
            intent="inspect_assets",
            instruction=text,
            execution_mode=mode,
            notes="Read-only project asset inspection requested.",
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
            needs_reference_analysis=has_ref,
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
