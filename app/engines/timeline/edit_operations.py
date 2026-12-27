"""Error types & shared helpers for transactional timeline edit operations."""

from __future__ import annotations


class TimelineConflictError(RuntimeError):
    """Raised when optimistic concurrency `expected_version` does not match stored version."""


class HistoryBoundaryError(RuntimeError):
    """Raised when Undo or Redo is requested at the boundary of persistent history."""

