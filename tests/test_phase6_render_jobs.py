"""Tests for Phase 6 render job cancellation, failure recovery & empty timeline guard."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_p6_jobs_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.engines.rendering.models import resolve_render_profile  # noqa: E402
from app.engines.rendering.render_manager import create_render_record  # noqa: E402
from app.main import app  # noqa: E402
from app.queue import worker  # noqa: E402


class TestPhase6RenderJobs(unittest.TestCase):
    client: TestClient

    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        _TEMP_DIR.cleanup()

    def test_01_empty_timeline_rejected(self) -> None:
        pid = self.client.post("/api/v1/projects", json={"name": "Empty Render"}).json()["id"]
        self.assertEqual(self.client.post(f"/api/v1/render/{pid}/preview").status_code, 400)
        self.assertEqual(self.client.post(f"/api/v1/render/{pid}", json={"preset": "standard"}).status_code, 400)

    def test_02_queued_render_cancellation(self) -> None:
        pid = self.client.post("/api/v1/projects", json={"name": "Cancel Render"}).json()["id"]
        worker.stop_worker()
        try:
            prof = resolve_render_profile("preview")
            job = worker.enqueue_job(pid, "render_video", {"profile": prof.model_dump()})
            create_render_record(job["id"], pid, 1, prof)

            r_cancel = self.client.post(f"/api/v1/render/jobs/{job['id']}/cancel")
            self.assertEqual(r_cancel.status_code, 200)
            self.assertEqual(r_cancel.json()["job"]["status"], "cancelled")

            r_prog = self.client.get(f"/api/v1/render/jobs/{job['id']}/progress")
            self.assertEqual(r_prog.status_code, 200)
            self.assertEqual(r_prog.json()["status"], "cancelled")
        finally:
            worker.start_worker()


if __name__ == "__main__":
    unittest.main()

