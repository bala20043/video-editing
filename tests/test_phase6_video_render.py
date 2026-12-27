"""Real FFmpeg video render integration test (preview & standard, multi-track, speed, integrity)."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_p6_vid_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app.main import app  # noqa: E402


def _make_clip(dest: Path, color: str, dur: float = 2.0, freq: int = 440) -> Path:
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg required")
    subprocess.run(
        [
            ff, "-y",
            "-f", "lavfi", "-i", f"color=c={color}:s=320x180:d={dur}:r=24",
            "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={dur}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(dest),
        ],
        capture_output=True, check=True, timeout=30,
    )
    return dest


class TestPhase6VideoRender(unittest.TestCase):
    client: TestClient
    clip_a: Path
    clip_b: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.clip_a = _make_clip(_TEMP_ROOT / "a.mp4", "#CC3322", 2.0, 440)
        cls.clip_b = _make_clip(_TEMP_ROOT / "b.mp4", "#2266CC", 2.0, 660)
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        _TEMP_DIR.cleanup()

    def _wait_render(self, job_id: str, timeout: float = 45.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            r = self.client.get(f"/api/v1/render/jobs/{job_id}")
            self.assertEqual(r.status_code, 200)
            data = r.json()
            if data["job"]["status"] in {"completed", "failed", "cancelled"}:
                return data
            time.sleep(0.2)
        self.fail(f"Render job {job_id} timed out")

    def test_01_preview_and_standard_multitrack_render_with_integrity(self) -> None:
        pid = self.client.post("/api/v1/projects", json={"name": "Render Test"}).json()["id"]
        with self.clip_a.open("rb") as fh:
            aid1 = self.client.post(f"/api/v1/projects/{pid}/media", data={"role": "raw"}, files={"file": ("a.mp4", fh, "video/mp4")}).json()["id"]
        with self.clip_b.open("rb") as fh:
            aid2 = self.client.post(f"/api/v1/projects/{pid}/media", data={"role": "raw"}, files={"file": ("b.mp4", fh, "video/mp4")}).json()["id"]

        raw_shas = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (config.PROJECTS_ROOT / pid / "raw").iterdir()}

        # Add clip 1 on V1 (0..1000ms trimmed, fade-in) & clip 2 on V2 overlay (800..1800ms, 2x speed)
        r1 = self.client.post(
            f"/api/v1/timeline/{pid}/clips",
            json={"track_id": "V1", "media_asset_id": aid1, "source_in_ms": 0, "source_out_ms": 1000, "timeline_start_ms": 0, "effects": {"fade_in_ms": 200}},
        )
        self.assertEqual(r1.status_code, 201)
        r2 = self.client.post(
            f"/api/v1/timeline/{pid}/clips",
            json={"track_id": "V2", "media_asset_id": aid2, "source_in_ms": 0, "source_out_ms": 2000, "timeline_start_ms": 800, "playback_speed": 2.0},
        )
        self.assertEqual(r2.status_code, 201)

        # Preview render (640x360)
        rp = self.client.post(f"/api/v1/render/{pid}/preview")
        self.assertEqual(rp.status_code, 202, rp.text)
        res_p = self._wait_render(rp.json()["job"]["id"])
        self.assertEqual(res_p["job"]["status"], "completed", res_p["job"].get("error_message"))
        self.assertTrue(res_p["render"]["validation"]["valid"])
        self.assertEqual(res_p["render"]["metadata"]["width"], 640)
        self.assertEqual(res_p["render"]["metadata"]["height"], 360)
        self.assertTrue(res_p["render"]["metadata"]["has_audio"])
        # Tmp dir cleaned on success
        self.assertFalse((config.TMP_ROOT / rp.json()["job"]["id"]).exists())

        # Standard export render (1280x720)
        rs = self.client.post(f"/api/v1/render/{pid}", json={"preset": "standard", "output_name": "final_cut"})
        self.assertEqual(rs.status_code, 202, rs.text)
        res_s = self._wait_render(rs.json()["job"]["id"])
        self.assertEqual(res_s["job"]["status"], "completed", res_s["job"].get("error_message"))
        self.assertEqual(res_s["render"]["metadata"]["width"], 1280)
        self.assertEqual(res_s["render"]["metadata"]["height"], 720)
        self.assertTrue(res_s["render"]["validation"]["decode_ok"])

        # Original media files completely untouched
        after_shas = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (config.PROJECTS_ROOT / pid / "raw").iterdir()}
        self.assertEqual(raw_shas, after_shas)


if __name__ == "__main__":
    unittest.main()

