"""Resolve writable FrameLab data paths without changing development defaults."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping


def data_root(repo_root: Path, environ: Mapping[str, str] | None = None) -> Path:
    """Use the configured app data directory, or the repository workspace in development."""
    env = os.environ if environ is None else environ
    configured = env.get("FRAMELAB_DATA_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    return Path(repo_root).resolve() / "workspace"


def motion_engine_root(repo_root: Path, environ: Mapping[str, str] | None = None) -> Path:
    env = os.environ if environ is None else environ
    configured = env.get("FRAMELAB_MOTION_ENGINE_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    return Path(repo_root).resolve() / "workspace" / "motion-educator"


def motion_workspace_root(engine_root: Path, environ: Mapping[str, str] | None = None) -> Path:
    env = os.environ if environ is None else environ
    configured = env.get("FRAMELAB_MOTION_WORKSPACE_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    return Path(engine_root).resolve()
