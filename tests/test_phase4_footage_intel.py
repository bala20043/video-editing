"""Automated tests for FrameLab Phase 4 — Raw Footage Intelligence Engine."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_p4_footage_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app.db.database import init_db, utc_now  # noqa: E402
from app.engines.footage_intel.duplicate_detection import detect_duplicates  # noqa: E402
from app.engines.footage_intel.models import RawVideoMetadata  # noqa: E402
from app.engines.footage_intel.video_probe import probe_raw_video  # noqa: E402
from app.main import app  # noqa: E402


def _ff() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg required")
    return exe


def _run_ff(cmd: list[str]) -> None:
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
    if p.returncode != 0:
        raise RuntimeError(p.stderr[-400:])


def _make_clip_with_audio(dest: Path) -> Path:
    vf = (
        "color=c=#181818:s=320x180:d=1.0:r=24[v0];"
        "color=c=#EAEAEA:s=320x180:d=1.0:r=24[v1];"
        "color=c=#2050B0:s=320x180:d=1.0:r=24[v2];"
        "[v0][v1][v2]concat=n=3:v=1:a=0[vout]"
    )
    af = (
        "sine=frequency=440:duration=1.2[a0];"
        "anullsrc=r=44100:cl=mono:d=0.8[a1];"
        "sine=frequency=520:duration=1.0[a2];"
        "[a0][a1][a2]concat=n=3:v=0:a=1[aout]"
    )
    _run_ff([
        _ff(), "-y",
        "-filter_complex", f"{vf};{af}",
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest",
        str(dest),
    ])
    return dest


def _make_no_audio_clip(dest: Path) -> Path:
    _run_ff([
        _ff(), "-y",
        "-f", "lavfi", "-i", "color=c=#55AA55:s=320x180:d=2.0:r=24",
        "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(dest),
    ])
    return dest


class TestPhase4FootageIntel(unittest.TestCase):
    client: TestClient
    clip_a: Path
    clip_no_audio: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.clip_a = _make_clip_with_audio(_TEMP_ROOT / "raw_a.mp4")
        cls.clip_no_audio = _make_no_audio_clip(_TEMP_ROOT / "raw_silent.mp4")
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        _TEMP_DIR.cleanup()

    def _create_project(self, name: str = "Footage Test") -> str:
        r = self.client.post("/api/v1/projects", json={"name": name})
        self.assertEqual(r.status_code, 201)
        return r.json()["id"]

    def _upload_raw(self, pid: str, path: Path, name: str | None = None) -> str:
        with path.open("rb") as fh:
            r = self.client.post(
                f"/api/v1/projects/{pid}/media",
                data={"role": "raw"},
                files={"file": (name or path.name, fh, "video/mp4")},
            )
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["id"]

    def _wait_job(self, jid: str, timeout: float = 35.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            r = self.client.get(f"/api/v1/jobs/{jid}")
            self.assertEqual(r.status_code, 200)
            data = r.json()
            if data["status"] in {"completed", "failed", "cancelled"}:
                return data
            time.sleep(0.15)
        self.fail(f"Job {jid} did not finish within {timeout}s")

    def test_01_video_probe_and_corrupt_video(self) -> None:
        meta = probe_raw_video("a1", "raw_a.mp4", self.clip_a)
        self.assertEqual(meta.width, 320)
        self.assertEqual(meta.height, 180)
        self.assertEqual(meta.aspect_ratio, "16:9")
        self.assertTrue(meta.has_audio)
        self.assertIsNotNone(meta.sha256)

        bad = _TEMP_ROOT / "bad.mp4"
        bad.write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            probe_raw_video("bad", "bad.mp4", bad)

    def test_02_duplicate_detection_exact_hash(self) -> None:
        m1 = RawVideoMetadata(asset_id="id-1", filename="a.mp4", sha256="abc123")
        m2 = RawVideoMetadata(asset_id="id-2", filename="b.mp4", sha256="abc123")
        dups = detect_duplicates([m1, m2], {})
        self.assertEqual(len(dups), 1)
        self.assertEqual(dups[0].match_type, "exact_duplicate")

    def test_03_multi_video_footage_analysis_api_and_persistence(self) -> None:
        pid = self._create_project("Multi Footage")
        aid1 = self._upload_raw(pid, self.clip_a, "raw_a.mp4")
        aid2 = self._upload_raw(pid, self.clip_a, "raw_a_dup.mp4")
        aid3 = self._upload_raw(pid, self.clip_no_audio, "raw_silent.mp4")

        r_job = self.client.post(
            "/api/v1/footage/analyse",
            json={"project_id": pid, "asset_ids": [aid1, aid2, aid3], "profile_name": "Raw Set 1"},
        )
        self.assertEqual(r_job.status_code, 202, r_job.text)
        final = self._wait_job(r_job.json()["id"])
        self.assertEqual(final["status"], "completed", final.get("error_message"))
        prof_id = final["result"]["profile_id"]

        # Persisted on disk & in SQLite
        prof_file = config.PROJECTS_ROOT / pid / "footage_profiles" / f"{prof_id}.json"
        self.assertTrue(prof_file.is_file())
        self.assertFalse((config.TMP_ROOT / r_job.json()["id"]).exists())

        r_get = self.client.get(f"/api/v1/footage/profiles/{prof_id}")
        self.assertEqual(r_get.status_code, 200)
        prof = r_get.json()
        self.assertEqual(len(prof["source_asset_ids"]), 3)
        self.assertGreaterEqual(len(prof["shots"]), 3)
        self.assertGreaterEqual(len(prof["duplicates"]), 1)
        # Missing audio clip handled gracefully
        silent_aud = next(a for a in prof["audio_analyses"] if a["asset_id"] == aid3)
        self.assertFalse(silent_aud["has_audio"])

    def test_04_db_migration_v2_to_v3_preserves_data(self) -> None:
        db = _TEMP_ROOT / "mig_v2_to_v3.sqlite"
        conn = sqlite3.connect(str(db))
        conn.executescript(
            """
            CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
            CREATE TABLE projects (
              id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
              aspect_ratio TEXT NOT NULL DEFAULT '16:9', resolution TEXT NOT NULL DEFAULT '1080p',
              fps INTEGER NOT NULL DEFAULT 30, status TEXT NOT NULL DEFAULT 'draft',
              selected_video_asset_id TEXT, timeline_json TEXT NOT NULL, edit_plan_json TEXT NOT NULL,
              created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE reference_profiles (
              id TEXT PRIMARY KEY, project_id TEXT NOT NULL, profile_name TEXT NOT NULL,
              source_asset_ids_json TEXT NOT NULL, storage_path TEXT NOT NULL, profile_json TEXT NOT NULL,
              engine_version TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            """
        )
        now = utc_now()
        conn.execute("INSERT INTO schema_migrations (version, applied_at) VALUES (1, ?)", (now,))
        conn.execute("INSERT INTO schema_migrations (version, applied_at) VALUES (2, ?)", (now,))
        conn.execute(
            "INSERT INTO projects (id, name, timeline_json, edit_plan_json, created_at, updated_at) VALUES (?, ?, '{}', '{}', ?, ?)",
            ("88888888-8888-4888-8888-888888888888", "Legacy v2 Project", now, now),
        )
        conn.commit()
        conn.close()

        init_db(db)
        conn2 = sqlite3.connect(str(db))
        try:
            ver = conn2.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
            self.assertGreaterEqual(ver, 3)
            row = conn2.execute("SELECT name FROM projects WHERE id = '88888888-8888-4888-8888-888888888888'").fetchone()
            self.assertEqual(row[0], "Legacy v2 Project")
            tables = {r[0] for r in conn2.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            for t in ("footage_profiles", "editing_plans", "agent_conversations", "agent_runs", "agent_tool_executions", "agent_activity_events"):
                self.assertIn(t, tables)
        finally:
            conn2.close()


if __name__ == "__main__":
    unittest.main()

