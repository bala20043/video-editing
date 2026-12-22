"""Automated tests for Phase 6: Professional Timeline & Editing Improvements."""

from __future__ import annotations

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
        self.tmp = Path(tempfile.mkdtemp(prefix="framelab-p6-test-"))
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

    def test_persistent_undo_redo_across_reload(self) -> None:
        p = self.client.post("/api/projects", json={"name": "Undo Persist"}).json()
        pid = p["project_id"]
        clip_v1 = {"id": "c1", "asset_id": None, "label": "T1", "kind": "text", "track": "T1", "timeline_start": 0.0, "duration": 2.0, "text": "Hello"}
        save = self.client.put(f"/api/projects/{pid}", json={
            "clips": [clip_v1],
            "undo_stack": ["[]"],
            "redo_stack": ["[{\"id\":\"future\"}]"],
        })
        self.assertEqual(save.status_code, 200)
        reopened = self.client.get(f"/api/projects/{pid}").json()
        self.assertEqual(len(reopened["undo_stack"]), 1)
        self.assertEqual(len(reopened["redo_stack"]), 1)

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
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=#0f172a:s=640x360:r=15:d=2.5", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(base)], check=True)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=#22c55e:s=200x200:d=1", "-frames:v", "1", str(ov)], check=True)

        p = self.client.post("/api/projects", json={"name": "Tamil Slide", "aspect_ratio": "16:9", "resolution": "720p"}).json()
        pid = p["project_id"]
        with base.open("rb") as f:
            ab = self.client.post(f"/api/projects/{pid}/assets", files={"file": ("base2.mp4", f, "video/mp4")}).json()
        with ov.open("rb") as f:
            ao = self.client.post(f"/api/projects/{pid}/assets", files={"file": ("ov2.png", f, "image/png")}).json()

        clips = [
            {"id": "v1", "asset_id": ab["id"], "label": "base", "kind": "video", "track": "V1", "timeline_start": 0.0, "duration": 2.5, "scale": 1.0},
            {"id": "v2", "asset_id": ao["id"], "label": "ov", "kind": "image", "track": "V2", "timeline_start": 0.0, "duration": 2.5, "pos_x": 0.55, "pos_y": 0.1, "scale": 0.35, "transition": "slide-left", "transition_duration": 0.6},
            {"id": "t1", "asset_id": None, "label": "Tamil", "kind": "text", "track": "T1", "timeline_start": 0.2, "duration": 2.0, "text": "வணக்கம் FrameLab", "font_size": 34, "color": "#ffffff"},
        ]
        self.client.put(f"/api/projects/{pid}", json={"clips": clips})
        self.client.post(f"/api/projects/{pid}/export")
        st = self._wait_export(pid)
        self.assertEqual(st.get("status"), "completed", st)


if __name__ == "__main__":
    unittest.main()

