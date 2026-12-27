"""Honest response generator summarizing real agent execution results."""

from __future__ import annotations

from typing import Any

from app.agent.models import ExecutionMode


def build_agent_summary(
    instruction: str,
    execution_mode: ExecutionMode,
    step_outputs: list[tuple[str, dict[str, Any]]],
    warnings: list[str] | None = None,
) -> str:
    header = f"[mode={execution_mode}] Completed request: \"{instruction}\"."
    lines = [header]
    for tool_name, out in step_outputs:
        s = out.get("summary")
        if s:
            lines.append(f"- {tool_name}: {s}")
    if warnings:
        for w in warnings:
            lines.append(f"Note: {w}")
    return "\n".join(lines)

