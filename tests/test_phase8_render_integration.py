"""End-to-end Phase 8 QA integration test: render MP4 -> run QA via API -> persist & rerun."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_p8_e2e_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.agent.tool_registry import get_tool  # noqa: E402
from app.main import app  # noqa: E402


def _make_clip(dest: Path) -> Path:
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg required")
    subprocess.run(
        [
            ff, "-y",
            "-f", "lavfi", "-i", "color=c=#2266AA:s=640x360:d=1.5:r=24",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(dest),
        ],
        capture_output=True, check=True, timeout=30,
    )
    return dest


class TestPhase8RenderIntegration(unittest.TestCase):
    client: TestClient
    clip: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.clip = _make_clip(_TEMP_ROOT / "qa_src.mp4")
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        _TEMP_DIR.cleanup()

    def _wait_job(self, job_id: str, timeout: float = 40.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            data = self.client.get(f"/api/v1/jobs/{job_id}").json()
            if data["status"] in {"completed", "failed", "cancelled"}:
                return data
            time.sleep(0.15)
        self.fail(f"Job {job_id} timed out")

    def test_01_full_render_then_qa_api_and_rerun(self) -> None:
        pid = self.client.post("/api/v1/projects", json={"name": "QA E2E"}).json()["id"]
        with self.clip.open("rb") as fh:
            aid = self.client.post(f"/api/v1/projects/{pid}/media", data={"role": "raw"}, files={"file": ("qa_src.mp4", fh, "video/mp4")}).json()["id"]
        self.client.post(f"/api/v1/timeline/{pid}/clips", json={"track_id": "V1", "media_asset_id": aid, "source_in_ms": 0, "source_out_ms": 1500, "timeline_start_ms": 0})

        # Render preview export
        rr = self.client.post(f"/api/v1/render/{pid}/preview")
        self.assertEqual(rr.status_code, 202)
        render_job_id = rr.json()["job"]["id"]
        export_id = rr.json()["render"]["id"]
        r_done = self._wait_job(render_job_id)
        self.assertEqual(r_done["status"], "completed", r_done.get("error_message"))

        # Run QA on the rendered export via persistent queue
        rq = self.client.post(f"/api/v1/qa/{pid}/exports/{export_id}")
        self.assertEqual(rq.status_code, 202)
        q_done = self._wait_job(rq.json()["job"]["id"])
        self.assertEqual(q_done["status"], "completed", q_done.get("error_message"))
        report_id = q_done["result"]["report_id"]

        # Retrieve report & findings
        rep = self.client.get(f"/api/v1/qa/reports/{report_id}")
        self.assertEqual(rep.status_code, 200)
        self.assertIn(rep.json()["overall_status"], ("passed", "passed_with_warnings"))
        self.assertIsNotNone(rep.json()["overall_score"])

        rf = self.client.get(f"/api/v1/qa/reports/{report_id}/findings")
        self.assertEqual(rf.status_code, 200)

        # Rerun QA
        rrun = self.client.post(f"/api/v1/qa/reports/{report_id}/rerun")
        self.assertEqual(rrun.status_code, 202)
        self.assertEqual(self._wait_job(rrun.json()["job"]["id"])["status"], "completed")

        # Verify Agent QA tool permissions
        for ro in ("get_qa_report", "inspect_qa_findings", "explain_quality_issue"):
            self.assertEqual(get_tool(ro).permission, "read_only")
        for an in ("run_export_quality_check", "rerun_qa_check"):
            self.assertEqual(get_tool(an).permission, "analysis")


if __name__ == "__main__":
    unittest.main()

