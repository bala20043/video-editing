"""Automated tests for Phase 4: AI-Powered Automatic Video Editing."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.services import multitrack_editor as mt


class AutoEditingAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="framelab-auto-test-"))
        self.orig_root = mt.PROJECTS_ROOT
        mt.PROJECTS_ROOT = self.tmp
        with mt._lock:
            mt._exports.clear()
        self.client = TestClient(app)

    def tearDown(self) -> None:
        mt.PROJECTS_ROOT = self.orig_root
        with mt._lock:
            mt._exports.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_options_and_invalid_upload(self) -> None:
        opts = self.client.get("/api/auto-edit/options")
        self.assertEqual(opts.status_code, 200)
        body = opts.json()
        self.assertIn("planner_mode", body)
        self.assertIn("transcription_available", body)

        bad = self.client.post(
            "/api/auto-edit/jobs",
            data={"instruction": "Fast reel"},
            files={"raw_videos": ("notes.txt", b"hello", "text/plain")},
        )
        self.assertEqual(bad.status_code, 400)
        self.assertIn("Unsupported format", bad.json()["detail"])

    def test_auto_edit_skips_black_adds_music_title_and_exports_real_mp4(self) -> None:
        vid = self.tmp / "black_and_active.mp4"
        mus = self.tmp / "bgm.wav"
        subprocess.run([
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=black:s=480x270:r=15:d=2.2",
            "-f", "lavfi", "-i", "testsrc=duration=3.2:size=480x270:rate=15",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=2.2",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=3.2",
            "-filter_complex", "[0:v][2:a][1:v][3:a]concat=n=2:v=1:a=1[v][a]",
            "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            str(vid),
        ], check=True)
        subprocess.run([
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "sine=frequency=220:duration=5",
            "-ar", "44100", str(mus),
        ], check=True)

        with vid.open("rb") as fv, mus.open("rb") as fm:
            res = self.client.post(
                "/api/auto-edit/jobs",
                data={
                    "instruction": "Fast-paced energetic highlight reel",
                    "target_duration": "3.0",
                    "aspect_ratio": "16:9",
                    "resolution": "720p",
                    "include_title": "true",
                },
                files=[
                    ("raw_videos", ("black_and_active.mp4", fv, "video/mp4")),
                    ("music_file", ("bgm.wav", fm, "audio/wav")),
                ],
            )
        self.assertEqual(res.status_code, 202, res.text)
        data = res.json()
        pid = data["project_id"]

        # Verify black & silence detected
        analysis = data["analysis"][0]
        self.assertGreaterEqual(len(analysis["black_intervals"]), 1)
        self.assertGreaterEqual(len(analysis["silence_intervals"]), 1)
        self.assertTrue(data["music_added"])

        # Verify real Phase 3 Multi-Track project created with V1 + A2 + T2
        proj = self.client.get(f"/api/projects/{pid}").json()
        tracks = {c["track"] for c in proj["clips"]}
        self.assertIn("V1", tracks)
        self.assertIn("A2", tracks)
        self.assertIn("T2", tracks)

        # Wait for real FFmpeg export
        deadline = time.time() + 45
        st = {}
        while time.time() < deadline:
            st = self.client.get(f"/api/auto-edit/jobs/{pid}").json()
            if st["export"]["status"] in {"completed", "failed"}:
                break
            time.sleep(0.4)

        self.assertEqual(st["export"]["status"], "completed", st)
        self.assertEqual(st["export"]["output"]["width"], 1280)
        self.assertEqual(st["export"]["output"]["height"], 720)
        pv = self.client.get(f"/api/projects/{pid}/export/preview")
        self.assertEqual(pv.status_code, 200)
        dl = self.client.get(f"/api/projects/{pid}/export/download")
        self.assertEqual(dl.status_code, 200)


if __name__ == "__main__":
    unittest.main()

