"""Automated tests for Phase 2: Reference-Based AI Video Editing.

Run from backend/:
    python -m unittest tests/test_style_editing.py -v
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.services import style_editing as svc


def _make_sample_mp4(dest: Path, duration: float = 3.0, color: str = "#224466", with_audio: bool = True) -> None:
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", f"testsrc=duration={duration}:size=320x240:rate=15",
    ]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
    if with_audio:
        cmd += ["-c:a", "aac", "-shortest"]
    cmd += [str(dest)]
    subprocess.run(cmd, check=True)


class StyleEditingAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="framelab-style-test-"))
        self.orig_root = svc.STYLE_ROOT
        self.orig_profiles = svc.PROFILES_ROOT
        self.orig_edits = svc.EDITS_ROOT
        svc.STYLE_ROOT = self.tmp_dir
        svc.PROFILES_ROOT = self.tmp_dir / "profiles"
        svc.EDITS_ROOT = self.tmp_dir / "edits"
        with svc._lock:
            svc._edit_jobs.clear()
        self.client = TestClient(app)

    def tearDown(self) -> None:
        svc.STYLE_ROOT = self.orig_root
        svc.PROFILES_ROOT = self.orig_profiles
        svc.EDITS_ROOT = self.orig_edits
        with svc._lock:
            svc._edit_jobs.clear()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_reject_invalid_reference_upload_and_bad_profile_id(self) -> None:
        bad = self.client.post(
            "/api/style/analyse",
            files={"references": ("notes.txt", b"hello", "text/plain")},
        )
        self.assertEqual(bad.status_code, 400)
        self.assertIn("Unsupported video format", bad.json()["detail"])

        too_many = self.client.post(
            "/api/style/analyse",
            files=[("references", (f"r{i}.mp4", b"0", "video/mp4")) for i in range(6)],
        )
        self.assertEqual(too_many.status_code, 400)
        self.assertIn("maximum of 5", too_many.json()["detail"].lower())

        bad_id = self.client.get("/api/style/profiles/BAD!")
        self.assertEqual(bad_id.status_code, 400)

    def test_full_analyse_crud_plan_and_export_real_ffmpeg(self) -> None:
        ref_mp4 = self.tmp_dir / "ref.mp4"
        raw_mp4 = self.tmp_dir / "raw.mp4"
        _make_sample_mp4(ref_mp4, duration=3.0, with_audio=True)
        _make_sample_mp4(raw_mp4, duration=4.0, with_audio=False)

        # 1. Real reference analysis
        with ref_mp4.open("rb") as f:
            res = self.client.post(
                "/api/style/analyse",
                data={"profile_name": "Test Reel Style"},
                files={"references": ("ref.mp4", f, "video/mp4")},
            )
        self.assertEqual(res.status_code, 200, res.text)
        profile = res.json()
        pid = profile["profile_id"]
        self.assertEqual(profile["name"], "Test Reel Style")
        self.assertEqual(profile["reference_count"], 1)
        self.assertTrue(len(profile["color_grade"]["palette"]) >= 1)
        self.assertTrue(len(profile["references"][0]["previews"]) >= 1)

        # Preview image serves cleanly
        prev_img = self.client.get(profile["references"][0]["previews"][0])
        self.assertEqual(prev_img.status_code, 200)
        self.assertEqual(prev_img.headers["content-type"], "image/jpeg")

        # 2. Update profile via PATCH
        patch = self.client.patch(
            f"/api/style/profiles/{pid}",
            json={"name": "Edited Style", "aspect_ratio": "9:16", "pacing": {"label": "fast", "target_shot_duration": 1.8}},
        )
        self.assertEqual(patch.status_code, 200)
        self.assertEqual(patch.json()["name"], "Edited Style")
        self.assertEqual(patch.json()["aspect_ratio"], "9:16")
        self.assertEqual(patch.json()["pacing"]["target_shot_duration"], 1.8)

        # 3. Create edit plan from raw footage (video-only clip without audio)
        with raw_mp4.open("rb") as f:
            plan_res = self.client.post(
                "/api/style/edits/plan",
                data={"profile_id": pid},
                files={"raw_clips": ("raw.mp4", f, "video/mp4")},
            )
        self.assertEqual(plan_res.status_code, 200, plan_res.text)
        plan = plan_res.json()
        eid = plan["edit_id"]
        self.assertGreaterEqual(len(plan["segments"]), 2)

        # 4. Render/export edited MP4
        ren_res = self.client.post(
            f"/api/style/edits/{eid}/render",
            json={"aspect_ratio": "9:16", "resolution": "720p"},
        )
        self.assertEqual(ren_res.status_code, 202, ren_res.text)

        deadline = time.time() + 30
        job = None
        while time.time() < deadline:
            poll = self.client.get(f"/api/style/edits/{eid}")
            self.assertEqual(poll.status_code, 200)
            job = poll.json()
            if job["status"] in {"completed", "failed"}:
                break
            time.sleep(0.5)

        self.assertIsNotNone(job)
        self.assertEqual(job["status"], "completed", job)
        self.assertEqual(job["output"]["width"], 720)
        self.assertEqual(job["output"]["height"], 1280)

        pv = self.client.get(f"/api/style/edits/{eid}/preview")
        self.assertEqual(pv.status_code, 200)
        self.assertEqual(pv.headers["content-type"], "video/mp4")

        dl = self.client.get(f"/api/style/edits/{eid}/download")
        self.assertEqual(dl.status_code, 200)
        self.assertIn("attachment", dl.headers.get("content-disposition", ""))

        # 5. Delete profile
        del_res = self.client.delete(f"/api/style/profiles/{pid}")
        self.assertEqual(del_res.status_code, 200)
        self.assertTrue(del_res.json()["deleted"])


if __name__ == "__main__":
    unittest.main()

