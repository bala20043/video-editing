"""SQLite database management with schema versioning, foreign keys, WAL, and transactions."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app import config

_init_lock = threading.Lock()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    target = (db_path or config.DB_PATH).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


@contextmanager
def get_conn(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = _connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
  version INTEGER PRIMARY KEY,
  applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  aspect_ratio TEXT NOT NULL DEFAULT '16:9',
  resolution TEXT NOT NULL DEFAULT '1080p',
  fps INTEGER NOT NULL DEFAULT 30,
  status TEXT NOT NULL DEFAULT 'draft',
  selected_video_asset_id TEXT,
  timeline_json TEXT NOT NULL,
  edit_plan_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS media_assets (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  role TEXT NOT NULL CHECK (role IN ('raw', 'reference', 'audio', 'image')),
  original_filename TEXT NOT NULL,
  stored_filename TEXT NOT NULL,
  storage_path TEXT NOT NULL,
  mime_type TEXT NOT NULL,
  file_size INTEGER NOT NULL CHECK (file_size >= 0),
  metadata_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
  job_type TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
  progress INTEGER NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
  stage TEXT NOT NULL DEFAULT 'Queued',
  payload_json TEXT NOT NULL DEFAULT '{}',
  result_json TEXT,
  error_message TEXT,
  cancel_requested INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  started_at TEXT,
  completed_at TEXT,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  event_type TEXT NOT NULL,
  message TEXT NOT NULL,
  data_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS application_settings (
  key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assistant_messages (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  role TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
  content TEXT NOT NULL,
  metadata_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_projects_updated_at ON projects(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_media_assets_project_role ON media_assets(project_id, role);
CREATE INDEX IF NOT EXISTS idx_jobs_status_created ON jobs(status, created_at ASC);
CREATE INDEX IF NOT EXISTS idx_jobs_project_id ON jobs(project_id);
CREATE INDEX IF NOT EXISTS idx_job_events_job_id ON job_events(job_id, id ASC);
CREATE INDEX IF NOT EXISTS idx_assistant_messages_project ON assistant_messages(project_id, created_at ASC);
"""


def default_timeline() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "tracks": [
            {"id": "V1", "kind": "video", "label": "Main Video", "muted": False, "locked": False},
            {"id": "V2", "kind": "video", "label": "Overlay / B-Roll", "muted": False, "locked": False},
            {"id": "V3", "kind": "video", "label": "Graphics", "muted": False, "locked": False},
            {"id": "A1", "kind": "audio", "label": "Dialogue / Speech", "muted": False, "locked": False},
            {"id": "A2", "kind": "audio", "label": "Music", "muted": False, "locked": False},
            {"id": "A3", "kind": "audio", "label": "SFX", "muted": False, "locked": False},
            {"id": "T1", "kind": "text", "label": "Captions", "muted": False, "locked": False},
            {"id": "T2", "kind": "text", "label": "Titles", "muted": False, "locked": False},
        ],
        "clips": [],
    }


def default_edit_plan() -> dict[str, Any]:
    return {
        "status": "not_generated",
        "note": "Placeholder contract — AI Editing Decision Engine arrives in Phase 4.",
        "segments": [],
        "transitions": [],
        "audio_notes": [],
    }


_SCHEMA_V2_SQL = """
CREATE TABLE IF NOT EXISTS reference_profiles (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  profile_name TEXT NOT NULL,
  source_asset_ids_json TEXT NOT NULL,
  storage_path TEXT NOT NULL,
  profile_json TEXT NOT NULL,
  engine_version TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_reference_profiles_project_id ON reference_profiles(project_id);
CREATE INDEX IF NOT EXISTS idx_reference_profiles_updated_at ON reference_profiles(updated_at DESC);
"""


_SCHEMA_V3_SQL = """
CREATE TABLE IF NOT EXISTS footage_profiles (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  profile_name TEXT NOT NULL,
  source_asset_ids_json TEXT NOT NULL,
  storage_path TEXT NOT NULL,
  profile_json TEXT NOT NULL,
  engine_version TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS editing_plans (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  source_footage_ids_json TEXT NOT NULL,
  reference_profile_ids_json TEXT NOT NULL,
  storage_path TEXT NOT NULL,
  plan_json TEXT NOT NULL,
  approval_status TEXT NOT NULL DEFAULT 'pending',
  engine_version TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_conversations (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_runs (
  id TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL REFERENCES agent_conversations(id) ON DELETE CASCADE,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  job_id TEXT REFERENCES jobs(id) ON DELETE SET NULL,
  instruction TEXT NOT NULL,
  execution_mode TEXT NOT NULL DEFAULT 'rule_based',
  status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'awaiting_approval', 'completed', 'failed', 'cancelled')),
  plan_json TEXT NOT NULL DEFAULT '[]',
  result_summary TEXT,
  approval_required INTEGER NOT NULL DEFAULT 0,
  approval_status TEXT NOT NULL DEFAULT 'not_required',
  error_message TEXT,
  created_at TEXT NOT NULL,
  started_at TEXT,
  completed_at TEXT,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_tool_executions (
  id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
  tool_name TEXT NOT NULL,
  description TEXT NOT NULL,
  input_json TEXT NOT NULL DEFAULT '{}',
  output_summary TEXT,
  status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'failed', 'skipped')),
  progress INTEGER NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
  error_message TEXT,
  started_at TEXT,
  completed_at TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_activity_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
  event_type TEXT NOT NULL,
  stage TEXT NOT NULL,
  message TEXT NOT NULL,
  data_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_footage_profiles_project_id ON footage_profiles(project_id);
CREATE INDEX IF NOT EXISTS idx_footage_profiles_updated_at ON footage_profiles(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_editing_plans_project_id ON editing_plans(project_id);
CREATE INDEX IF NOT EXISTS idx_editing_plans_updated_at ON editing_plans(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_conversations_project ON agent_conversations(project_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_runs_conversation ON agent_runs(conversation_id, created_at ASC);
CREATE INDEX IF NOT EXISTS idx_agent_runs_project ON agent_runs(project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_tool_exec_run ON agent_tool_executions(run_id, created_at ASC);
CREATE INDEX IF NOT EXISTS idx_agent_activity_run ON agent_activity_events(run_id, id ASC);
"""


_SCHEMA_V4_SQL = """
CREATE TABLE IF NOT EXISTS timelines (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL UNIQUE REFERENCES projects(id) ON DELETE CASCADE,
  version INTEGER NOT NULL DEFAULT 1,
  history_cursor INTEGER NOT NULL DEFAULT 0,
  timeline_json TEXT NOT NULL,
  edl_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS timeline_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  timeline_id TEXT NOT NULL REFERENCES timelines(id) ON DELETE CASCADE,
  seq_index INTEGER NOT NULL,
  operation TEXT NOT NULL,
  snapshot_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_timeline_history_seq ON timeline_history(timeline_id, seq_index);
CREATE INDEX IF NOT EXISTS idx_timelines_project_id ON timelines(project_id);
"""


_SCHEMA_V5_SQL = """
CREATE TABLE IF NOT EXISTS render_outputs (
  id TEXT PRIMARY KEY,
  job_id TEXT NOT NULL UNIQUE REFERENCES jobs(id) ON DELETE CASCADE,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  timeline_version INTEGER NOT NULL,
  profile_name TEXT NOT NULL,
  storage_path TEXT,
  output_filename TEXT,
  file_size INTEGER NOT NULL DEFAULT 0,
  duration_ms INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
  profile_json TEXT NOT NULL,
  validation_json TEXT NOT NULL DEFAULT '{}',
  metadata_json TEXT NOT NULL DEFAULT '{}',
  error_message TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_render_outputs_project_id ON render_outputs(project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_render_outputs_job_id ON render_outputs(job_id);
"""


_SCHEMA_V6_SQL = """
CREATE TABLE IF NOT EXISTS overlays (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  overlay_type TEXT NOT NULL CHECK (overlay_type IN ('title', 'lower_third', 'motion_graphic', 'caption')),
  template TEXT NOT NULL,
  start_ms INTEGER NOT NULL CHECK (start_ms >= 0),
  duration_ms INTEGER NOT NULL CHECK (duration_ms > 0),
  layer_index INTEGER NOT NULL DEFAULT 0,
  spec_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_overlays_project_id ON overlays(project_id, layer_index ASC, start_ms ASC);
"""


_SCHEMA_V7_SQL = """
CREATE TABLE IF NOT EXISTS qa_reports (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  render_job_id TEXT NOT NULL,
  export_id TEXT NOT NULL REFERENCES render_outputs(id) ON DELETE CASCADE,
  overall_status TEXT NOT NULL CHECK (overall_status IN ('passed', 'passed_with_warnings', 'failed', 'inconclusive')),
  overall_score REAL,
  summary TEXT NOT NULL DEFAULT '',
  report_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS qa_findings (
  id TEXT PRIMARY KEY,
  report_id TEXT NOT NULL REFERENCES qa_reports(id) ON DELETE CASCADE,
  category TEXT NOT NULL,
  severity TEXT NOT NULL CHECK (severity IN ('info', 'warning', 'error')),
  code TEXT NOT NULL,
  message TEXT NOT NULL,
  start_ms INTEGER,
  end_ms INTEGER,
  recommended_action TEXT,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_qa_reports_project_id ON qa_reports(project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_qa_reports_export_id ON qa_reports(export_id);
CREATE INDEX IF NOT EXISTS idx_qa_findings_report_id ON qa_findings(report_id);
"""


_SCHEMA_V8_SQL = """
CREATE TABLE IF NOT EXISTS audio_ducking_settings (
  project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
  enabled INTEGER NOT NULL DEFAULT 0,
  duck_amount_db REAL NOT NULL DEFAULT -10.0,
  attack_ms INTEGER NOT NULL DEFAULT 150,
  release_ms INTEGER NOT NULL DEFAULT 450,
  regions_json TEXT NOT NULL DEFAULT '[]',
  updated_at TEXT NOT NULL
);
"""


def init_db(db_path: Path | None = None) -> None:
    with _init_lock:
        config.ensure_data_dirs()
        with get_conn(db_path) as conn:
            conn.executescript(_SCHEMA_SQL)
            v1_row = conn.execute(
                "SELECT version FROM schema_migrations WHERE version = 1"
            ).fetchone()
            if not v1_row:
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (1, ?)",
                    (utc_now(),),
                )

            # Safe, additive migration v1 -> v2 (preserves all existing Phase 2 data)
            v2_row = conn.execute(
                "SELECT version FROM schema_migrations WHERE version = 2"
            ).fetchone()
            if not v2_row:
                conn.executescript(_SCHEMA_V2_SQL)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (2, ?)",
                    (utc_now(),),
                )

            # Safe, additive migration v2 -> v3 (preserves all existing Phase 2 & 3 data)
            v3_row = conn.execute(
                "SELECT version FROM schema_migrations WHERE version = 3"
            ).fetchone()
            if not v3_row:
                conn.executescript(_SCHEMA_V3_SQL)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (3, ?)",
                    (utc_now(),),
                )

            # Safe, additive migration v3 -> v4 (preserves all existing Phase 2-4 data)
            v4_row = conn.execute(
                "SELECT version FROM schema_migrations WHERE version = 4"
            ).fetchone()
            if not v4_row:
                conn.executescript(_SCHEMA_V4_SQL)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (4, ?)",
                    (utc_now(),),
                )

            # Safe, additive migration v4 -> v5 (preserves all existing Phase 2-5 data)
            v5_row = conn.execute(
                "SELECT version FROM schema_migrations WHERE version = 5"
            ).fetchone()
            if not v5_row:
                conn.executescript(_SCHEMA_V5_SQL)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (5, ?)",
                    (utc_now(),),
                )

            # Safe, additive migration v5 -> v6 (preserves all existing Phase 2-6 data)
            v6_row = conn.execute(
                "SELECT version FROM schema_migrations WHERE version = 6"
            ).fetchone()
            if not v6_row:
                conn.executescript(_SCHEMA_V6_SQL)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (6, ?)",
                    (utc_now(),),
                )

            # Safe, additive migration v6 -> v7 (preserves all existing Phase 2-7 data)
            v7_row = conn.execute(
                "SELECT version FROM schema_migrations WHERE version = 7"
            ).fetchone()
            if not v7_row:
                conn.executescript(_SCHEMA_V7_SQL)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (7, ?)",
                    (utc_now(),),
                )

            # Safe, additive migration v7 -> v8 (preserves all existing Phase 2-9 data)
            v8_row = conn.execute(
                "SELECT version FROM schema_migrations WHERE version = 8"
            ).fetchone()
            if not v8_row:
                conn.executescript(_SCHEMA_V8_SQL)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (8, ?)",
                    (utc_now(),),
                )

            conn.execute(
                "INSERT OR IGNORE INTO application_settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                ("queue_concurrency", json.dumps(1), utc_now()),
            )
            conn.execute(
                "INSERT OR IGNORE INTO application_settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                ("temp_retention_hours", json.dumps(24), utc_now()),
            )

