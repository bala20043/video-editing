"""Automated tests for Phase 6: Professional Timeline & Editing Improvements."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from app.main import app
from app.services import multitrack_editor as mt


class ProfessionalTimelineTests(unittest.TestCase):
    def setUp(self) -> None:
        mt._export_queue.join()
        self.tmp = Path(tempfile.mkdtemp(prefix="framelab-p6-test-"))
        self.orig_root = mt.PROJECTS_ROOT
        mt.PROJECTS_ROOT = self.tmp
        with mt._lock:
            mt._exports.clear()
        self.client = TestClient(app)

    def tearDown(self) -> None:
        mt._export_queue.join()
        mt.PROJECTS_ROOT = self.orig_root
        with mt._lock:
            mt._exports.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _wait_export(self, pid: str, timeout: float = 40.0) -> dict:
        deadline = time.time() + timeout
        st = {}
        while time.time() < deadline:
            st = self.client.get(f"/api/projects/{pid}/export").json()
            if st["status"] in {"completed", "failed"}:
                return st
            time.sleep(0.4)
        return st

    def _mean_red(self, mp4: Path, t: float, region: str) -> float:
        png = self.tmp / f"{mp4.stem}_{t:.1f}_{region}.png"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(t), "-i", str(mp4), "-frames:v", "1", str(png)], check=True)
        arr = np.asarray(Image.open(png).convert("RGB"), dtype=np.float32) / 255.0
        h, w, _ = arr.shape
        if region == "left":
            return float(arr[:, : w // 2, 0].mean())
        return float(arr[:, w // 2 :, 0].mean())

    def test_persistent_undo_redo_restores_timeline_after_reload(self) -> None:
        p = self.client.post("/api/projects", json={"name": "Undo Persist"}).json()
        pid = p["project_id"]
        clip_one = {"id": "c1", "asset_id": None, "label": "Caption one", "kind": "text", "track": "T1", "timeline_start": 0.0, "duration": 2.0, "text": "First caption"}
        clip_two = {"id": "c2", "asset_id": None, "label": "Title two", "kind": "text", "track": "T2", "timeline_start": 2.5, "duration": 3.0, "text": "Second title"}
        state_one = [clip_one]
        state_two = [clip_one, clip_two]

        saved = self.client.put(f"/api/projects/{pid}", json={"clips": state_one, "undo_stack": ["[]", "[]"]})
        self.assertEqual(saved.status_code, 200)
        saved = self.client.put(f"/api/projects/{pid}", json={
            "clips": state_two,
            "undo_stack": ["[]", "[]", json.dumps(state_one, ensure_ascii=False), json.dumps(state_one, ensure_ascii=False)],
        })
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(len(saved.json()["undo_stack"]), 2, "Repeated snapshots should be collapsed")

        # A fresh GET represents reopening the saved project in a newly loaded browser.
        reopened = self.client.get(f"/api/projects/{pid}").json()
        self.assertEqual([clip["id"] for clip in reopened["clips"]], ["c1", "c2"])
        undone = self.client.post(f"/api/projects/{pid}/history/undo")
        self.assertEqual(undone.status_code, 200, undone.text)
        self.assertEqual([clip["id"] for clip in undone.json()["clips"]], ["c1"])
        self.assertEqual(len(undone.json()["redo_stack"]), 1)

        # Reload after Undo, then Redo must restore the edited state and persist the new stacks.
        reopened_after_undo = self.client.get(f"/api/projects/{pid}").json()
        self.assertEqual([clip["id"] for clip in reopened_after_undo["clips"]], ["c1"])
        redone = self.client.post(f"/api/projects/{pid}/history/redo")
        self.assertEqual(redone.status_code, 200, redone.text)
        self.assertEqual([clip["id"] for clip in redone.json()["clips"]], ["c1", "c2"])
        reopened_after_redo = self.client.get(f"/api/projects/{pid}").json()
        self.assertEqual([clip["id"] for clip in reopened_after_redo["clips"]], ["c1", "c2"])

        # Repeating save/reopen and the opposite pair must not duplicate or corrupt history.
        saved_again = self.client.put(f"/api/projects/{pid}", json={
            "clips": reopened_after_redo["clips"],
            "undo_stack": reopened_after_redo["undo_stack"],
            "redo_stack": reopened_after_redo["redo_stack"],
        })
        self.assertEqual(saved_again.status_code, 200)
        self.assertEqual([clip["id"] for clip in self.client.post(f"/api/projects/{pid}/history/undo").json()["clips"]], ["c1"])
        self.assertEqual([clip["id"] for clip in self.client.post(f"/api/projects/{pid}/history/redo").json()["clips"]], ["c1", "c2"])

    def test_corrupt_history_snapshots_are_discarded_without_changing_clips(self) -> None:
        p = self.client.post("/api/projects", json={"name": "Corrupt History"}).json()
        pid = p["project_id"]
        clip = {"id": "c1", "asset_id": None, "label": "Caption", "kind": "text", "track": "T1", "timeline_start": 0.0, "duration": 2.0, "text": "Keep me"}
        saved = self.client.put(f"/api/projects/{pid}", json={"clips": [clip], "undo_stack": ["not-json", "{}"]})
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["undo_stack"], [])
        result = self.client.post(f"/api/projects/{pid}/history/undo")
        self.assertEqual(result.status_code, 200)
        self.assertEqual([item["id"] for item in result.json()["clips"]], ["c1"])

    def test_overlay_position_and_keyframe_animation_in_ffmpeg_export(self) -> None:
        base = self.tmp / "base.mp4"
        red = self.tmp / "red.png"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=#111827:s=640x360:r=15:d=3", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(base)], check=True)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=#ff3300:s=200x200:d=1", "-frames:v", "1", str(red)], check=True)

        p = self.client.post("/api/projects", json={"name": "Keyframe Export", "aspect_ratio": "16:9", "resolution": "720p"}).json()
        pid = p["project_id"]
        with base.open("rb") as f:
            ab = self.client.post(f"/api/projects/{pid}/assets", files={"file": ("base.mp4", f, "video/mp4")}).json()
        with red.open("rb") as f:
            ar = self.client.post(f"/api/projects/{pid}/assets", files={"file": ("red.png", f, "image/png")}).json()

        clips = [
            {"id": "v1", "asset_id": ab["id"], "label": "base", "kind": "video", "track": "V1", "timeline_start": 0.0, "duration": 3.0, "pos_x": 0.0, "pos_y": 0.0, "scale": 1.0},
            {"id": "v2", "asset_id": ar["id"], "label": "red", "kind": "image", "track": "V2", "timeline_start": 0.0, "duration": 3.0, "pos_x": 0.04, "pos_y": 0.25, "scale": 0.28, "opacity": 0.9, "kf_enabled": True, "kf_end_x": 0.68, "kf_end_y": 0.25, "kf_end_scale": 0.28, "kf_end_opacity": 0.9},
        ]
        self.client.put(f"/api/projects/{pid}", json={"clips": clips})
        self.client.post(f"/api/projects/{pid}/export")
        st = self._wait_export(pid)
        self.assertEqual(st.get("status"), "completed", st)
        mp4 = mt.get_export_file(pid)

        # At t=0.2s red overlay is on LEFT; at t=2.7s red overlay has moved to RIGHT
        left_start = self._mean_red(mp4, 0.2, "left")
        right_start = self._mean_red(mp4, 0.2, "right")
        left_end = self._mean_red(mp4, 2.7, "left")
        right_end = self._mean_red(mp4, 2.7, "right")
        self.assertGreater(left_start, right_start, f"Expected red on left at start: {left_start} vs {right_start}")
        self.assertGreater(right_end, left_end, f"Expected red on right at end: {right_end} vs {left_end}")

    def test_slide_left_transition_and_tamil_caption_export(self) -> None:
        base = self.tmp / "base2.mp4"
        ov = self.tmp / "ov2.png"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=#0f172a:s=640x360:r=15:d=3.0", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(base)], check=True)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=#22c55e:s=200x200:d=1", "-frames:v", "1", str(ov)], check=True)

        p = self.client.post("/api/projects", json={"name": "Tamil Slide", "aspect_ratio": "16:9", "resolution": "720p"}).json()
        pid = p["project_id"]
        with base.open("rb") as f:
            ab = self.client.post(f"/api/projects/{pid}/assets", files={"file": ("base2.mp4", f, "video/mp4")}).json()
        with ov.open("rb") as f:
            ao = self.client.post(f"/api/projects/{pid}/assets", files={"file": ("ov2.png", f, "image/png")}).json()

        clips = [
            {"id": "v1", "asset_id": ab["id"], "label": "base", "kind": "video", "track": "V1", "timeline_start": 0.0, "duration": 3.0, "scale": 1.0},
            {"id": "v2", "asset_id": ao["id"], "label": "ov", "kind": "image", "track": "V2", "timeline_start": 0.0, "duration": 3.0, "pos_x": 0.55, "pos_y": 0.1, "scale": 0.35, "transition": "slide-left", "transition_duration": 0.6},
            {"id": "t1", "asset_id": None, "label": "Tamil T1", "kind": "text", "track": "T1", "timeline_start": 0.5, "duration": 2.2, "text": "தமிழ் எழுத்துகள் அழகாக இணைகின்றன — கொஞ்சம் நேரத்தில் வணக்கம்!", "font_size": 34, "color": "#ffffff"},
            {"id": "t2", "asset_id": None, "label": "English T2", "kind": "text", "track": "T2", "timeline_start": 0.5, "duration": 2.2, "text": "FrameLab English captions 2026", "font_size": 42, "color": "#ffffff"},
        ]
        self.client.put(f"/api/projects/{pid}", json={"clips": clips})
        self.client.post(f"/api/projects/{pid}/export")
        st = self._wait_export(pid)
        self.assertEqual(st.get("status"), "completed", st)

        mp4 = mt.get_export_file(pid)
        self.assertIsNotNone(mp4)
        # Extract frame BEFORE captions start (t=0.1s) and DURING captions (t=1.4s)
        f_before = self.tmp / "cap_before.png"
        f_during = self.tmp / "cap_during.png"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "0.1", "-i", str(mp4), "-frames:v", "1", str(f_before)], check=True)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "1.4", "-i", str(mp4), "-frames:v", "1", str(f_during)], check=True)

        arr_before = np.asarray(Image.open(f_before).convert("L"), dtype=np.float32)
        arr_during = np.asarray(Image.open(f_during).convert("L"), dtype=np.float32)
        h, w = arr_before.shape
        # Bottom Tamil caption band and center English title band must both contain rendered text pixels.
        bottom_band_during = arr_during[int(h * 0.78):int(h * 0.96), int(w * 0.15):int(w * 0.85)]
        bottom_band_before = arr_before[int(h * 0.78):int(h * 0.96), int(w * 0.15):int(w * 0.85)]
        center_band_during = arr_during[int(h * 0.40):int(h * 0.60), int(w * 0.25):int(w * 0.75)]
        center_band_before = arr_before[int(h * 0.40):int(h * 0.60), int(w * 0.25):int(w * 0.75)]

        self.assertGreater(int((bottom_band_during > 200).sum()), 300, "Expected visible bright Tamil caption pixels on T1")
        self.assertGreater(int((bottom_band_during > 200).sum()), int((bottom_band_before > 200).sum()) + 200)
        self.assertGreater(int((center_band_during > 200).sum()), 200, "Expected visible bright English caption pixels on T2")
        self.assertGreater(int((center_band_during > 200).sum()), int((center_band_before > 200).sum()) + 150)

    def test_tamil_ass_generation_contains_padding_and_timings(self) -> None:
        ass_path = self.tmp / "tamil_check.ass"
        mt._write_tamil_ass(
            ass_path,
            [
                {"track": "T1", "timeline_start": 0.5, "duration": 2.0, "text": "தமிழ் (கொ, கோ)", "font_size": 34, "color": "#ffffff"},
                {"track": "T2", "timeline_start": 1.0, "duration": 1.5, "text": "FrameLab தமிழ்", "font_size": 42, "color": "#ffe066"},
            ],
            1280,
            720,
        )
        content = ass_path.read_text(encoding="utf-8")
        self.assertIn("ScriptType: v4.00+", content)
        self.assertIn("BorderStyle", content)
        self.assertIn("\u00a0தமிழ் (கொ, கோ)\u00a0", content)
        self.assertIn("\u00a0FrameLab தமிழ்\u00a0", content)
        self.assertIn("0:00:00.50,0:00:02.50", content)
        self.assertIn("0:00:01.00,0:00:02.50", content)


if __name__ == "__main__":
    unittest.main()

