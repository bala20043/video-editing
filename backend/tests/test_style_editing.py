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

    def test_intelligent_footage_selection_prefers_active_over_black(self) -> None:
        clip = self.tmp_dir / "black_then_active.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=black:s=320x240:r=15:d=2.5",
            "-f", "lavfi", "-i", "testsrc=duration=2.5:size=320x240:rate=15",
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
            "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            str(clip),
        ], check=True)
        windows = svc._score_video_windows(clip, duration=5.0, window_dur=1.8)
        self.assertGreaterEqual(len(windows), 2)
        dark = windows[0]
        active = windows[-1]
        self.assertGreater(active["score"], dark["score"], f"Expected active > dark: {windows}")

    def test_dissolve_xfade_transition_render_reduces_duration(self) -> None:
        ref = self.tmp_dir / "ref_d.mp4"
        c1 = self.tmp_dir / "c1.mp4"
        c2 = self.tmp_dir / "c2.mp4"
        _make_sample_mp4(ref, duration=2.0, with_audio=True)
        _make_sample_mp4(c1, duration=2.0, with_audio=True)
        _make_sample_mp4(c2, duration=2.0, with_audio=False)

        with ref.open("rb") as f:
            prof = self.client.post("/api/style/analyse", data={"profile_name": "Dissolve Test"}, files={"references": ("ref_d.mp4", f, "video/mp4")}).json()
        pid = prof["profile_id"]
        self.client.patch(f"/api/style/profiles/{pid}", json={"transitions": {"style": "dissolve", "duration": 0.5}})

        with c1.open("rb") as f1, c2.open("rb") as f2:
            plan = self.client.post(
                "/api/style/edits/plan",
                data={"profile_id": pid},
                files=[("raw_clips", ("c1.mp4", f1, "video/mp4")), ("raw_clips", ("c2.mp4", f2, "video/mp4"))],
            ).json()
        eid = plan["edit_id"]

        # Send explicit 2 segments with dissolve 0.5s -> expected duration ~3.5s (vs 4.0s hard cut)
        segs = [
            {"clip_file": plan["raw_clips"][0]["filename"], "source_start": 0.0, "source_end": 2.0, "transition": "dissolve", "transition_duration": 0.5},
            {"clip_file": plan["raw_clips"][1]["filename"], "source_start": 0.0, "source_end": 2.0, "transition": "clean-cut", "transition_duration": 0.0},
        ]
        ren = self.client.post(f"/api/style/edits/{eid}/render", json={"segments": segs, "aspect_ratio": "16:9", "resolution": "720p"})
        self.assertEqual(ren.status_code, 202)
        job = self._wait_edit(eid)
        self.assertEqual(job["status"], "completed", job)
        self.assertLess(job["output"]["duration"], 3.85, f"Expected xfade overlap < 3.85s, got {job['output']['duration']}")
        self.assertGreater(job["output"]["duration"], 3.1)

    def test_warm_vs_cool_grade_shifts_color_balance(self) -> None:
        import numpy as np
        from PIL import Image

        gray = self.tmp_dir / "gray.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=#808080:s=320x240:r=15:d=1.5",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(gray),
        ], check=True)

        rb_diffs: dict[str, float] = {}
        for warmth in ("warm", "cool"):
            with gray.open("rb") as f:
                prof = self.client.post("/api/style/analyse", data={"profile_name": warmth}, files={"references": ("gray.mp4", f, "video/mp4")}).json()
            pid = prof["profile_id"]
            self.client.patch(f"/api/style/profiles/{pid}", json={"color_grade": {"warmth": warmth, "brightness": 0.0, "contrast": 1.0, "saturation": 1.0}, "transitions": {"style": "hard-cut", "duration": 0.0}})
            with gray.open("rb") as f:
                plan = self.client.post("/api/style/edits/plan", data={"profile_id": pid}, files={"raw_clips": ("gray.mp4", f, "video/mp4")}).json()
            eid = plan["edit_id"]
            self.client.post(f"/api/style/edits/{eid}/render", json={"aspect_ratio": "16:9", "resolution": "720p"})
            job = self._wait_edit(eid)
            self.assertEqual(job["status"], "completed", job)
            out_mp4 = svc.get_edit_output_file(eid)
            frame_png = self.tmp_dir / f"{warmth}.png"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "0.5", "-i", str(out_mp4), "-frames:v", "1", str(frame_png)], check=True)
            rgb = np.asarray(Image.open(frame_png).convert("RGB"), dtype=np.float32) / 255.0
            rb_diffs[warmth] = float(rgb[:, :, 0].mean() - rgb[:, :, 2].mean())

        self.assertGreater(rb_diffs["warm"], rb_diffs["cool"], f"Expected warm R-B > cool R-B: {rb_diffs}")

    def test_timeline_trim_and_reorder_change_export_duration(self) -> None:
        clip = self.tmp_dir / "trim_src.mp4"
        _make_sample_mp4(clip, duration=4.0, with_audio=False)
        with clip.open("rb") as f:
            prof = self.client.post("/api/style/analyse", data={"profile_name": "Trim Test"}, files={"references": ("trim_src.mp4", f, "video/mp4")}).json()
        pid = prof["profile_id"]
        self.client.patch(f"/api/style/profiles/{pid}", json={"transitions": {"style": "hard-cut", "duration": 0.0}})
        with clip.open("rb") as f:
            plan = self.client.post("/api/style/edits/plan", data={"profile_id": pid}, files={"raw_clips": ("trim_src.mp4", f, "video/mp4")}).json()
        eid = plan["edit_id"]
        segs = [
            {"clip_file": plan["raw_clips"][0]["filename"], "source_start": 1.0, "source_end": 2.2, "transition": "hard-cut", "transition_duration": 0.0},
            {"clip_file": plan["raw_clips"][0]["filename"], "source_start": 0.0, "source_end": 1.0, "transition": "hard-cut", "transition_duration": 0.0},
        ]
        self.client.post(f"/api/style/edits/{eid}/render", json={"segments": segs, "aspect_ratio": "1:1", "resolution": "720p"})
        job = self._wait_edit(eid)
        self.assertEqual(job["status"], "completed", job)
        self.assertAlmostEqual(job["output"]["duration"], 2.2, delta=0.25)

    def _wait_edit(self, edit_id: str, timeout: float = 40.0) -> dict:
        deadline = time.time() + timeout
        job = {}
        while time.time() < deadline:
            job = self.client.get(f"/api/style/edits/{edit_id}").json()
            if job.get("status") in {"completed", "failed"}:
                return job
            time.sleep(0.4)
        return job


if __name__ == "__main__":
    unittest.main()

