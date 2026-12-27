"""Tests for Phase 7 overlay REST API CRUD, templates & Agent approval tools."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_p7_api_")
os.environ["FRAMELAB_DATA_ROOT"] = str(Path(_TEMP_DIR.name) / "data")
os.environ["FRAMELAB_DB_PATH"] = str(Path(_TEMP_DIR.name) / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.agent.tool_registry import get_tool  # noqa: E402
from app.main import app  # noqa: E402


class TestPhase7OverlayAPI(unittest.TestCase):
    client: TestClient

    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        _TEMP_DIR.cleanup()

    def test_01_overlay_crud_and_templates(self) -> None:
        rt = self.client.get("/api/v1/overlays/templates")
        self.assertEqual(rt.status_code, 200)
        self.assertIn("lower_third", rt.json()["templates"])

        pid = self.client.post("/api/v1/projects", json={"name": "Overlay CRUD"}).json()["id"]
        rc = self.client.post(
            f"/api/v1/overlays/{pid}",
            json={"overlay_type": "title", "template": "educational_title", "text": "வணக்கம் FrameLab", "start_ms": 0, "duration_ms": 2000},
        )
        self.assertEqual(rc.status_code, 201, rc.text)
        oid = rc.json()["id"]
        self.assertEqual(rc.json()["text"], "வணக்கம் FrameLab")

        rl = self.client.get(f"/api/v1/overlays/{pid}")
        self.assertEqual(len(rl.json()["overlays"]), 1)

        rp = self.client.patch(f"/api/v1/overlays/{pid}/{oid}", json={"text": "Updated Title", "start_ms": 500})
        self.assertEqual(rp.status_code, 200)
        self.assertEqual(rp.json()["text"], "Updated Title")
        self.assertEqual(rp.json()["start_ms"], 500)

        rd = self.client.delete(f"/api/v1/overlays/{pid}/{oid}")
        self.assertEqual(rd.status_code, 200)
        self.assertTrue(rd.json()["deleted"])

    def test_02_agent_overlay_tools_require_approval(self) -> None:
        for name in (
            "create_title_overlay", "create_lower_third", "create_motion_graphic",
            "create_caption_overlay", "update_overlay", "remove_overlay", "preview_overlay",
        ):
            self.assertEqual(get_tool(name).permission, "state_modifying")


if __name__ == "__main__":
    unittest.main()

