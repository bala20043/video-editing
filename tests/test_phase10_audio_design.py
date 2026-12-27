"""Tests for Phase 10 waveforms, volume automation, music ducking, FFmpeg render & Agent tools."""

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

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_p10_audio_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app.agent.tool_registry import get_tool  # noqa: E402
from app.engines.audio.automation import build_volume_expression, normalize_keyframes  # noqa: E402
from app.engines.audio.ducking import build_ducking_gain_expr  # noqa: E402
from app.engines.audio.models import DuckingRegion, DuckingSettings, VolumeKeyframe  # noqa: E402
from app.main import app  # noqa: E402


def _ff() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg required")
    return exe


def _make_wav(dest: Path, freq: int = 440, dur: float = 2.5) -> Path:
    subprocess.run(
        [_ff(), "-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={dur}", str(dest)],
        capture_output=True, check=True, timeout=30,
    )
    return dest


def _make_video(dest: Path, dur: float = 2.5) -> Path:
    subprocess.run(
        [_ff(), "-y", "-f", "lavfi", "-i", f"color=c=#1E293B:s=320x180:d={dur}:r=24", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(dest)],
        capture_output=True, check=True, timeout=30,
    )
    return dest


class TestPhase10AudioDesign(unittest.TestCase):
    client: TestClient
    vid: Path
    vo_wav: Path
    bgm_wav: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.vid = _make_video(_TEMP_ROOT / "bg.mp4", 2.5)
        cls.vo_wav = _make_wav(_TEMP_ROOT / "vo.wav", 520, 2.0)
        cls.bgm_wav = _make_wav(_TEMP_ROOT / "bgm.wav", 220, 2.5)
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
            time.sleep(0.15)
        self.fail(f"Render {job_id} timed out")

    def test_01_automation_and_ducking_expressions(self) -> None:
        kfs = normalize_keyframes([
            VolumeKeyframe(time_ms=1000, volume=0.4),
            VolumeKeyframe(time_ms=0, volume=1.0),
            VolumeKeyframe(time_ms=1000, volume=0.3),  # dedupe last wins
        ])
        self.assertEqual([k.time_ms for k in kfs], [0, 1000])
        self.assertEqual(kfs[1].volume, 0.3)

        expr = build_volume_expression(kfs, base_volume=1.0)
        self.assertIsNotNone(expr)
        assert expr is not None
        self.assertIn("if(lt(t,", expr)

        ds = DuckingSettings(
            project_id="p1",
            enabled=True,
            duck_amount_db=-12.0,
            attack_ms=150,
            release_ms=400,
            regions=[DuckingRegion(start_ms=500, end_ms=1500)],
        )
        dexpr = build_ducking_gain_expr(ds)
        self.assertIsNotNone(dexpr)
        assert dexpr is not None
        self.assertIn("if(lt(t,", dexpr)

    def test_02_waveform_generation_and_caching(self) -> None:
        pid = self.client.post("/api/v1/projects", json={"name": "Waveform Proj"}).json()["id"]
        with self.bgm_wav.open("rb") as fh:
            aid = self.client.post(f"/api/v1/projects/{pid}/media", data={"role": "audio"}, files={"file": ("bgm.wav", fh, "audio/wav")}).json()["id"]

        r1 = self.client.get(f"/api/v1/audio/{pid}/assets/{aid}/waveform", params={"bins": 40})
        self.assertEqual(r1.status_code, 200, r1.text)
        self.assertFalse(r1.json()["cached"])
        self.assertEqual(len(r1.json()["peaks"]), 40)

        r2 = self.client.get(f"/api/v1/audio/{pid}/assets/{aid}/waveform", params={"bins": 40})
        self.assertEqual(r2.status_code, 200)
        self.assertTrue(r2.json()["cached"])

    def test_03_end_to_end_voiceover_music_automation_and_ducking_render(self) -> None:
        pid = self.client.post("/api/v1/projects", json={"name": "Full Audio Mix"}).json()["id"]
        with self.vid.open("rb") as fh:
            vid_id = self.client.post(f"/api/v1/projects/{pid}/media", data={"role": "raw"}, files={"file": ("bg.mp4", fh, "video/mp4")}).json()["id"]
        with self.vo_wav.open("rb") as fh:
            vo_id = self.client.post(f"/api/v1/projects/{pid}/media", data={"role": "audio"}, files={"file": ("vo.wav", fh, "audio/wav")}).json()["id"]
        with self.bgm_wav.open("rb") as fh:
            bgm_id = self.client.post(f"/api/v1/projects/{pid}/media", data={"role": "audio"}, files={"file": ("bgm.wav", fh, "audio/wav")}).json()["id"]

        orig_shas = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (config.PROJECTS_ROOT / pid / "audio").iterdir()}

        # Set track gain & category on A2 (Music)
        self.client.patch(f"/api/v1/timeline/{pid}/tracks/A2", json={"gain": 0.8, "category": "music"})
        self.client.post(f"/api/v1/timeline/{pid}/clips", json={"track_id": "V1", "media_asset_id": vid_id, "source_in_ms": 0, "source_out_ms": 2000, "timeline_start_ms": 0})
        vo_clip = self.client.post(f"/api/v1/timeline/{pid}/clips", json={"track_id": "A1", "media_asset_id": vo_id, "source_in_ms": 0, "source_out_ms": 1800, "timeline_start_ms": 200}).json()["clip"]["id"]
        bgm_clip = self.client.post(f"/api/v1/timeline/{pid}/clips", json={"track_id": "A2", "media_asset_id": bgm_id, "source_in_ms": 0, "source_out_ms": 2000, "timeline_start_ms": 0}).json()["clip"]["id"]

        # Update clip volume automation keyframes & fades
        ra = self.client.patch(
            f"/api/v1/audio/{pid}/clips/{bgm_clip}/automation",
            json={
                "volume": 0.9,
                "audio_fade_in_ms": 150,
                "audio_fade_out_ms": 200,
                "volume_keyframes": [{"time_ms": 0, "volume": 1.0}, {"time_ms": 1000, "volume": 0.5}, {"time_ms": 2000, "volume": 1.0}],
            },
        )
        self.assertEqual(ra.status_code, 200, ra.text)
        self.assertEqual(len(ra.json()["clip"]["effects"]["volume_keyframes"]), 3)

        # Save music ducking settings
        rd = self.client.put(
            f"/api/v1/audio/{pid}/ducking",
            json={
                "enabled": True,
                "duck_amount_db": -10.0,
                "attack_ms": 120,
                "release_ms": 300,
                "regions": [{"start_ms": 200, "end_ms": 1800}],
            },
        )
        self.assertEqual(rd.status_code, 200, rd.text)
        self.assertTrue(rd.json()["enabled"])

        # Real FFmpeg render with VO + ducked automated BGM!
        rr = self.client.post(f"/api/v1/render/{pid}/preview")
        self.assertEqual(rr.status_code, 202)
        res = self._wait_render(rr.json()["job"]["id"])
        self.assertEqual(res["job"]["status"], "completed", res["job"].get("error_message"))
        self.assertTrue(res["render"]["validation"]["valid"])
        self.assertTrue(res["render"]["metadata"]["has_audio"])

        # Original audio untouched
        after_shas = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (config.PROJECTS_ROOT / pid / "audio").iterdir()}
        self.assertEqual(orig_shas, after_shas)
        self.assertTrue(vo_clip)

    def test_04_agent_audio_tool_permissions(self) -> None:
        self.assertEqual(get_tool("list_audio_assets").permission, "read_only")
        self.assertEqual(get_tool("configure_music_ducking").permission, "state_modifying")


if __name__ == "__main__":
    unittest.main()

