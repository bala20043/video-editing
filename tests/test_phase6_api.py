"""Tests for Phase 6 render API endpoints & Agent approval-gated render tools."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_p6_api_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.agent.tool_registry import get_tool  # noqa: E402
from app.main import app  # noqa: E402


class TestPhase6API(unittest.TestCase):
    client: TestClient

    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        _TEMP_DIR.cleanup()

    def test_01_render_api_listing_and_404_checks(self) -> None:
        pid = self.client.post("/api/v1/projects", json={"name": "API Render"}).json()["id"]
        r_list = self.client.get(f"/api/v1/render/{pid}/jobs")
        self.assertEqual(r_list.status_code, 200)
        self.assertEqual(r_list.json()["renders"], [])

        missing = "00000000-0000-4000-8000-000000000888"
        self.assertEqual(self.client.get(f"/api/v1/render/jobs/{missing}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/render/jobs/{missing}/progress").status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/render/jobs/{missing}/output").status_code, 404)

    def test_02_agent_render_tools_permissions(self) -> None:
        for ro in ("get_render_status", "get_render_progress", "inspect_render_output"):
            self.assertEqual(get_tool(ro).permission, "read_only")
        for sm in ("render_preview", "start_video_export", "cancel_render"):
            self.assertEqual(get_tool(sm).permission, "state_modifying")


if __name__ == "__main__":
    unittest.main()

