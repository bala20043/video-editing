"""Automated backend test suite for FrameLab Phase 2.

Tests run against an isolated temporary FRAMELAB_DATA_ROOT / FRAMELAB_DB_PATH
so the repository's runtime `data/` directory remains clean.
"""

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

# Configure isolated temp storage BEFORE importing app modules
_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_phase2_test_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

# Ensure repo root is importable
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app.db.database import get_conn, init_db, utc_now  # noqa: E402
from app.main import app  # noqa: E402
from app.queue import worker  # noqa: E402


def _make_sample_mp4(dest: Path) -> Path:
    """Create a tiny valid 0.5s MP4 with color video and silent audio using ffmpeg."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is required for media upload tests.")
    cmd = [
        ffmpeg,
        "-y",
        "-f", "lavfi",
        "-i", "color=c=blue:s=320x180:d=0.5:r=30",
        "-f", "lavfi",
        "-i", "anullsrc=r=44100:cl=mono",
        "-shortest",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-movflags", "+faststart",
        str(dest),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0 or not dest.is_file():
        raise RuntimeError(f"ffmpeg failed to create sample MP4: {proc.stderr[:400]}")
    return dest


def _make_sample_png(dest: Path) -> Path:
    from PIL import Image

    img = Image.new("RGB", (64, 64), color=(30, 144, 255))
    img.save(dest, format="PNG")
    return dest


class TestPhase2Backend(unittest.TestCase):
    client: TestClient
    sample_mp4: Path
    sample_png: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.sample_mp4 = _make_sample_mp4(_TEMP_ROOT / "sample_clip.mp4")
        cls.sample_png = _make_sample_png(_TEMP_ROOT / "sample_img.png")
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        _TEMP_DIR.cleanup()

    def _create_project(self, name: str = "Test Project") -> dict:
        resp = self.client.post(
            "/api/v1/projects",
            json={
                "name": name,
                "description": "Phase 2 automated test project",
                "aspect_ratio": "16:9",
                "resolution": "1080p",
                "fps": 30,
            },
        )
        self.assertEqual(resp.status_code, 201, resp.text)
        return resp.json()

    def _wait_for_job(self, job_id: str, timeout: float = 5.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            r = self.client.get(f"/api/v1/jobs/{job_id}")
            self.assertEqual(r.status_code, 200, r.text)
            data = r.json()
            if data["status"] in {"completed", "failed", "cancelled"}:
                return data
            time.sleep(0.1)
        self.fail(f"Job {job_id} did not reach terminal state within {timeout}s")

    def test_01_health_endpoint(self) -> None:
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["status"], "healthy")
        self.assertEqual(data["schema_version"], config.SCHEMA_VERSION)
        self.assertEqual(data["queue_concurrency"], 1)
        self.assertTrue(data["ffmpeg_available"])
        self.assertTrue(data["ffprobe_available"])
        self.assertTrue(data["whisper_model_present"])

    def test_02_database_tables_and_persistence(self) -> None:
        self.assertTrue(config.DB_PATH.is_file())
        conn = sqlite3.connect(str(config.DB_PATH))
        try:
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            for expected in (
                "schema_migrations",
                "projects",
                "media_assets",
                "jobs",
                "job_events",
                "application_settings",
                "assistant_messages",
            ):
                self.assertIn(expected, tables, f"Missing SQLite table: {expected}")
            ver = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
            self.assertEqual(ver, config.SCHEMA_VERSION)
        finally:
            conn.close()

    def test_03_project_crud_and_directories(self) -> None:
        proj = self._create_project("Alpha Edit")
        pid = proj["id"]

        # Verify expected directory layout
        proj_dir = config.PROJECTS_ROOT / pid
        self.assertTrue(proj_dir.is_dir())
        for sub in config.PROJECT_SUBDIRS:
            self.assertTrue((proj_dir / sub).is_dir(), f"Missing subdir: {sub}")

        # Get single project
        r_get = self.client.get(f"/api/v1/projects/{pid}")
        self.assertEqual(r_get.status_code, 200)
        self.assertEqual(r_get.json()["name"], "Alpha Edit")

        # List projects
        r_list = self.client.get("/api/v1/projects")
        self.assertEqual(r_list.status_code, 200)
        ids = [p["id"] for p in r_list.json()["projects"]]
        self.assertIn(pid, ids)

        # Home screen summary
        r_home = self.client.get(f"/api/v1/projects/{pid}/home")
        self.assertEqual(r_home.status_code, 200)
        home = r_home.json()
        self.assertEqual(home["project"]["id"], pid)
        self.assertIn("timeline_summary", home)
        self.assertIn("assistant_messages", home)
        self.assertIn("recent_jobs", home)
        self.assertEqual(home["reference_status"], "not_analysed")
        self.assertEqual(home["qa_status"], "not_run")

        # Invalid UUID check
        self.assertEqual(self.client.get("/api/v1/projects/not-a-uuid").status_code, 400)
        self.assertEqual(self.client.get("/api/v1/projects/00000000-0000-4000-8000-000000000000").status_code, 404)

    def test_04_media_upload_range_streaming_and_auto_select(self) -> None:
        proj = self._create_project("Media Test")
        pid = proj["id"]

        # Upload raw MP4
        with self.sample_mp4.open("rb") as fh:
            r_raw = self.client.post(
                f"/api/v1/projects/{pid}/media",
                data={"role": "raw"},
                files={"file": ("my_raw_video.mp4", fh, "video/mp4")},
            )
        self.assertEqual(r_raw.status_code, 201, r_raw.text)
        raw_asset = r_raw.json()
        self.assertEqual(raw_asset["role"], "raw")
        self.assertEqual(raw_asset["original_filename"], "my_raw_video.mp4")
        self.assertGreater(raw_asset["file_size"], 0)
        self.assertEqual(raw_asset["metadata"].get("width"), 320)
        self.assertEqual(raw_asset["metadata"].get("height"), 180)
        self.assertGreater(raw_asset["metadata"].get("duration", 0), 0)

        # Auto-selected as Home preview video
        r_home = self.client.get(f"/api/v1/projects/{pid}/home")
        self.assertEqual(r_home.status_code, 200)
        self.assertEqual(r_home.json()["selected_video"]["id"], raw_asset["id"])

        # Upload reference MP4 & image
        with self.sample_mp4.open("rb") as fh:
            r_ref = self.client.post(
                f"/api/v1/projects/{pid}/media",
                data={"role": "reference"},
                files={"file": ("ref_style.mp4", fh, "video/mp4")},
            )
        self.assertEqual(r_ref.status_code, 201, r_ref.text)

        with self.sample_png.open("rb") as fh:
            r_img = self.client.post(
                f"/api/v1/projects/{pid}/media",
                data={"role": "image"},
                files={"file": ("logo.png", fh, "image/png")},
            )
        self.assertEqual(r_img.status_code, 201, r_img.text)
        self.assertEqual(r_img.json()["metadata"].get("width"), 64)

        # Verify list filtering
        r_list = self.client.get(f"/api/v1/projects/{pid}/media", params={"role": "reference"})
        self.assertEqual(r_list.status_code, 200)
        self.assertEqual(len(r_list.json()["assets"]), 1)

        # Verify HTTP Range streaming (206 Partial Content)
        stream_url = raw_asset["stream_url"]
        r_range = self.client.get(stream_url, headers={"Range": "bytes=0-99"})
        self.assertEqual(r_range.status_code, 206)
        self.assertIn("Content-Range", r_range.headers)
        self.assertTrue(r_range.headers["Content-Range"].startswith("bytes 0-99/"))
        self.assertEqual(len(r_range.content), 100)

        # Verify invalid Range -> 416
        r_bad_range = self.client.get(stream_url, headers={"Range": "bytes=99999999-100000000"})
        self.assertEqual(r_bad_range.status_code, 416)

        # Verify stored file uses UUID name (not original filename)
        stored_files = list((config.PROJECTS_ROOT / pid / "raw").iterdir())
        self.assertEqual(len(stored_files), 1)
        self.assertNotEqual(stored_files[0].name, "my_raw_video.mp4")
        self.assertTrue(stored_files[0].name.endswith(".mp4"))

    def test_05_upload_validation_and_path_security(self) -> None:
        proj = self._create_project("Security Test")
        pid = proj["id"]

        # Disallowed extension
        r_exe = self.client.post(
            f"/api/v1/projects/{pid}/media",
            data={"role": "raw"},
            files={"file": ("malware.exe", b"MZdummy", "application/octet-stream")},
        )
        self.assertEqual(r_exe.status_code, 400)

        # Empty file
        r_empty = self.client.post(
            f"/api/v1/projects/{pid}/media",
            data={"role": "raw"},
            files={"file": ("empty.mp4", b"", "video/mp4")},
        )
        self.assertEqual(r_empty.status_code, 400)

        # Fake/corrupt MP4 payload
        r_fake = self.client.post(
            f"/api/v1/projects/{pid}/media",
            data={"role": "raw"},
            files={"file": ("fake.mp4", b"this is not a real mp4 file", "video/mp4")},
        )
        self.assertEqual(r_fake.status_code, 400)

        # Invalid role
        r_role = self.client.post(
            f"/api/v1/projects/{pid}/media",
            data={"role": "../../evil"},
            files={"file": ("ok.mp4", self.sample_mp4.read_bytes(), "video/mp4")},
        )
        self.assertEqual(r_role.status_code, 400)

        # Path traversal attempt in asset_id
        r_trav = self.client.get(f"/api/v1/projects/{pid}/media/..%2F..%2Fetc%2Fpasswd/stream")
        self.assertIn(r_trav.status_code, (400, 404))

    def test_06_timeline_edit_plan_and_undo_redo_contracts(self) -> None:
        proj = self._create_project("Timeline Test")
        pid = proj["id"]

        r_tl = self.client.get(f"/api/v1/projects/{pid}/timeline")
        self.assertEqual(r_tl.status_code, 200)
        tl = r_tl.json()
        self.assertIn("tracks", tl)
        self.assertIn("clips", tl)

        # Save modified timeline
        updated_tracks = tl["tracks"]
        updated_clips = [{"id": "c1", "track_id": "v1", "timeline_start": 0.0, "duration": 4.5}]
        r_save = self.client.put(
            f"/api/v1/projects/{pid}/timeline",
            json={"tracks": updated_tracks, "clips": updated_clips},
        )
        self.assertEqual(r_save.status_code, 200)
        self.assertEqual(len(r_save.json()["clips"]), 1)

        # Home reflects updated timeline duration
        r_home = self.client.get(f"/api/v1/projects/{pid}/home")
        self.assertEqual(r_home.json()["timeline_summary"]["clip_count"], 1)
        self.assertEqual(r_home.json()["timeline_summary"]["duration_sec"], 4.5)

        # Edit plan endpoint
        r_plan = self.client.get(f"/api/v1/projects/{pid}/edit-plan")
        self.assertEqual(r_plan.status_code, 200)
        self.assertEqual(r_plan.json().get("status"), "not_generated")
        self.assertIn("segments", r_plan.json())

        # Undo / Redo contracts now wired to real persistent engine (409 at empty history boundary)
        self.assertEqual(self.client.post(f"/api/v1/projects/{pid}/timeline/undo").status_code, 409)
        self.assertEqual(self.client.post(f"/api/v1/projects/{pid}/timeline/redo").status_code, 409)

    def test_07_reference_analysis_job_and_sse(self) -> None:
        proj = self._create_project("Ref Job Test")
        pid = proj["id"]

        with self.sample_mp4.open("rb") as fh:
            r_ref = self.client.post(
                f"/api/v1/projects/{pid}/media",
                data={"role": "reference"},
                files={"file": ("reference.mp4", fh, "video/mp4")},
            )
        self.assertEqual(r_ref.status_code, 201)
        ref_id = r_ref.json()["id"]

        r_job = self.client.post(
            "/api/v1/reference/analyse",
            json={"project_id": pid, "asset_ids": [ref_id], "profile_name": "Creator Pace"},
        )
        self.assertEqual(r_job.status_code, 202, r_job.text)
        jid = r_job.json()["id"]

        final = self._wait_for_job(jid)
        self.assertEqual(final["status"], "completed")
        self.assertFalse(final["result"]["placeholder"])
        self.assertIn("profile_id", final["result"])

        # Events API
        r_ev = self.client.get(f"/api/v1/jobs/{jid}/events")
        self.assertEqual(r_ev.status_code, 200)
        events = r_ev.json()["events"]
        self.assertGreaterEqual(len(events), 3)

        # SSE stream emits events and done
        with self.client.stream("GET", f"/api/v1/jobs/{jid}/stream") as resp:
            self.assertEqual(resp.status_code, 200)
            body = "".join(resp.iter_text())
        self.assertIn("event: done", body)

    def test_08_assistant_instruction_and_history(self) -> None:
        proj = self._create_project("Assistant Test")
        pid = proj["id"]

        r_send = self.client.post(
            f"/api/v1/projects/{pid}/assistant/messages",
            json={"instruction": "Cut silences and add punch-in zooms"},
        )
        self.assertEqual(r_send.status_code, 202, r_send.text)
        jid = r_send.json()["job"]["id"]
        final = self._wait_for_job(jid)
        self.assertEqual(final["status"], "completed")
        self.assertTrue(final["result"]["placeholder"])

        r_hist = self.client.get(f"/api/v1/projects/{pid}/assistant/messages")
        self.assertEqual(r_hist.status_code, 200)
        msgs = r_hist.json()["messages"]
        self.assertEqual(len(msgs), 2)
        self.assertEqual(msgs[0]["role"], "user")
        self.assertEqual(msgs[1]["role"], "assistant")

    def test_09_job_cancellation_and_restart_recovery(self) -> None:
        # Pause worker briefly by testing cancel on a directly inserted queued job
        now = utc_now()
        fake_queued_id = "11111111-1111-4111-8111-111111111111"
        fake_running_id = "22222222-2222-4222-8222-222222222222"
        worker.stop_worker()
        try:
            with get_conn() as conn:
                conn.execute(
                    "INSERT INTO jobs (id, project_id, job_type, status, progress, stage, payload_json, created_at, updated_at) VALUES (?, NULL, 'reference_analysis', 'queued', 0, 'Queued', '{}', ?, ?)",
                    (fake_queued_id, now, now),
                )
                conn.execute(
                    "INSERT INTO jobs (id, project_id, job_type, status, progress, stage, payload_json, created_at, updated_at) VALUES (?, NULL, 'reference_analysis', 'running', 50, 'Running', '{}', ?, ?)",
                    (fake_running_id, now, now),
                )

            # Cancel queued job
            r_cancel = self.client.post(f"/api/v1/jobs/{fake_queued_id}/cancel")
            self.assertEqual(r_cancel.status_code, 200)
            self.assertEqual(r_cancel.json()["status"], "cancelled")

            # Restart recovery marks running job as failed
            recovered = worker.recover_stale_jobs()
            self.assertGreaterEqual(recovered, 1)
            r_rec = self.client.get(f"/api/v1/jobs/{fake_running_id}")
            self.assertEqual(r_rec.status_code, 200)
            self.assertEqual(r_rec.json()["status"], "failed")
            self.assertIn("restart", (r_rec.json()["error_message"] or "").lower())
        finally:
            worker.start_worker()


if __name__ == "__main__":
    unittest.main()
