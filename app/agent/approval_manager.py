"""Permission & approval manager distinguishing read-only/analysis from state-modifying actions."""

from __future__ import annotations

from app.agent.models import ToolPermission

_APPROVAL_REQUIRED_PERMISSIONS: frozenset[ToolPermission] = frozenset(
    {"state_modifying", "destructive"}
)


def requires_approval(permission: ToolPermission) -> bool:
    """Read-only, analysis, and plan generation run when requested; state/destructive require approval."""
    return permission in _APPROVAL_REQUIRED_PERMISSIONS


def plan_requires_approval(permissions: list[ToolPermission]) -> bool:
    return any(requires_approval(p) for p in permissions)

