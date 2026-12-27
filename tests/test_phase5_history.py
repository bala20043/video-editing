"""Tests for Phase 5 persistent transactional Undo/Redo history."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_p5_hist_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.engines.timeline.timeline_manager import get_timeline, redo_timeline, undo_timeline  # noqa: E402
from app.main import app  # noqa: E402


def _make_mp4(dest: Path) -> Path:
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg required")
    subprocess.run(
        [
            ff, "-y",
            "-f", "lavfi", "-i", "color=c=#4444AA:s=320x180:d=3.0:r=24",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(dest),
        ],
        capture_output=True, check=True, timeout=30,
    )
    return dest


class TestPhase5History(unittest.TestCase):
    client: TestClient
    sample_mp4: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.sample_mp4 = _make_mp4(_TEMP_ROOT / "hist_src.mp4")
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        _TEMP_DIR.cleanup()

    def test_01_undo_redo_sequence_and_branch_clear(self) -> None:
        r = self.client.post("/api/v1/projects", json={"name": "History Proj"})
        pid = r.json()["id"]
        with self.sample_mp4.open("rb") as fh:
            aid = self.client.post(
                f"/api/v1/projects/{pid}/media",
                data={"role": "raw"},
                files={"file": ("hist_src.mp4", fh, "video/mp4")},
            ).json()["id"]

        # Op 1: add clip A
        c1 = self.client.post(
            f"/api/v1/timeline/{pid}/clips",
            json={"track_id": "V1", "media_asset_id": aid, "source_in_ms": 0, "source_out_ms": 1000, "timeline_start_ms": 0},
        ).json()["clip"]["id"]
        # Op 2: add clip B
        self.client.post(
            f"/api/v1/timeline/{pid}/clips",
            json={"track_id": "V1", "media_asset_id": aid, "source_in_ms": 0, "source_out_ms": 1000, "timeline_start_ms": 1000},
        )
        # Op 3: move clip A -> fails (overlaps B on V1!) -> must NOT corrupt state or history
        r_fail = self.client.patch(
            f"/api/v1/timeline/{pid}/clips/{c1}",
            json={"timeline_start_ms": 1200},
        )
        self.assertEqual(r_fail.status_code, 400)
        self.assertEqual(len(self.client.get(f"/api/v1/timeline/{pid}").json()["clips"]), 2)

        # Undo once -> back to 1 clip
        u1 = self.client.post(f"/api/v1/timeline/{pid}/undo")
        self.assertEqual(u1.status_code, 200)
        self.assertEqual(len(u1.json()["clips"]), 1)

        # Undo twice -> back to 0 clips
        u2 = self.client.post(f"/api/v1/timeline/{pid}/undo")
        self.assertEqual(u2.status_code, 200)
        self.assertEqual(len(u2.json()["clips"]), 0)

        # Undo past beginning -> 409
        self.assertEqual(self.client.post(f"/api/v1/timeline/{pid}/undo").status_code, 409)

        # Redo once -> back to 1 clip (direct engine check simulating restart)
        re1 = redo_timeline(pid)
        self.assertEqual(len(re1.clips), 1)

        # New edit after Undo clears redo branch
        self.client.post(
            f"/api/v1/timeline/{pid}/clips",
            json={"track_id": "V2", "media_asset_id": aid, "source_in_ms": 0, "source_out_ms": 1500, "timeline_start_ms": 0},
        )
        hist = self.client.get(f"/api/v1/timeline/{pid}/history").json()
        self.assertTrue(hist["can_undo"])
        self.assertFalse(hist["can_redo"])

        # Re-read & undo directly via manager (simulates restart persistence)
        u_after = undo_timeline(pid)
        self.assertEqual(len(u_after.clips), 1)
        self.assertEqual(len(get_timeline(pid).clips), 1)


if __name__ == "__main__":
    unittest.main()

