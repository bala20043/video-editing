"""Tests for Phase 6 multitrack audio mixing, mute/solo & silent export."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_p6_aud_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def _make_video_no_audio(dest: Path) -> Path:
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg required")
    subprocess.run(
        [ff, "-y", "-f", "lavfi", "-i", "color=c=black:s=320x180:d=2.0:r=24", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(dest)],
        capture_output=True, check=True, timeout=30,
    )
    return dest


def _make_wav(dest: Path, freq: int = 440) -> Path:
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg required")
    subprocess.run(
        [ff, "-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration=2.0", str(dest)],
        capture_output=True, check=True, timeout=30,
    )
    return dest


class TestPhase6AudioRender(unittest.TestCase):
    client: TestClient
    vid_only: Path
    aud_a: Path
    aud_b: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.vid_only = _make_video_no_audio(_TEMP_ROOT / "v_only.mp4")
        cls.aud_a = _make_wav(_TEMP_ROOT / "a1.wav", 440)
        cls.aud_b = _make_wav(_TEMP_ROOT / "a2.wav", 660)
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        _TEMP_DIR.cleanup()

    def _wait_render(self, job_id: str, timeout: float = 40.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            data = self.client.get(f"/api/v1/render/jobs/{job_id}").json()
            if data["job"]["status"] in {"completed", "failed", "cancelled"}:
                return data
            time.sleep(0.2)
        self.fail(f"Render {job_id} timed out")

    def test_01_multitrack_audio_mix_and_mute_solo(self) -> None:
        pid = self.client.post("/api/v1/projects", json={"name": "Audio Mix"}).json()["id"]
        with self.vid_only.open("rb") as fh:
            vid_id = self.client.post(f"/api/v1/projects/{pid}/media", data={"role": "raw"}, files={"file": ("v_only.mp4", fh, "video/mp4")}).json()["id"]
        with self.aud_a.open("rb") as fh:
            a1_id = self.client.post(f"/api/v1/projects/{pid}/media", data={"role": "audio"}, files={"file": ("a1.wav", fh, "audio/wav")}).json()["id"]
        with self.aud_b.open("rb") as fh:
            a2_id = self.client.post(f"/api/v1/projects/{pid}/media", data={"role": "audio"}, files={"file": ("a2.wav", fh, "audio/wav")}).json()["id"]

        self.client.post(f"/api/v1/timeline/{pid}/clips", json={"track_id": "V1", "media_asset_id": vid_id, "source_in_ms": 0, "source_out_ms": 1500, "timeline_start_ms": 0})
        self.client.post(f"/api/v1/timeline/{pid}/clips", json={"track_id": "A1", "media_asset_id": a1_id, "source_in_ms": 0, "source_out_ms": 1500, "timeline_start_ms": 0, "effects": {"volume": 0.6, "audio_fade_in_ms": 200}})
        self.client.post(f"/api/v1/timeline/{pid}/clips", json={"track_id": "A2", "media_asset_id": a2_id, "source_in_ms": 0, "source_out_ms": 1000, "timeline_start_ms": 500, "effects": {"volume": 0.4, "audio_fade_out_ms": 200}})

        r_mix = self.client.post(f"/api/v1/render/{pid}/preview")
        self.assertEqual(r_mix.status_code, 202)
        res = self._wait_render(r_mix.json()["job"]["id"])
        self.assertEqual(res["job"]["status"], "completed", res["job"].get("error_message"))
        self.assertTrue(res["render"]["metadata"]["has_audio"])

        # Mute both audio tracks -> output should validly contain NO audio stream
        self.client.patch(f"/api/v1/timeline/{pid}/tracks/A1", json={"muted": True})
        self.client.patch(f"/api/v1/timeline/{pid}/tracks/A2", json={"muted": True})
        r_mute = self.client.post(f"/api/v1/render/{pid}/preview")
        res_m = self._wait_render(r_mute.json()["job"]["id"])
        self.assertEqual(res_m["job"]["status"], "completed", res_m["job"].get("error_message"))
        self.assertFalse(res_m["render"]["metadata"]["has_audio"])


if __name__ == "__main__":
    unittest.main()

