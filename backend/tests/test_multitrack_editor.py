"""Automated tests for Phase 3: Manual Multi-Track Video Editor.

Tests project CRUD, video/image/audio asset upload, saving/reopening timeline,
validation errors, and real FFmpeg multi-track compositing export (V1 video +
V2 image overlay + A1 audio with volume/fade + T1 text overlay).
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
from app.services import multitrack_editor as svc


class MultiTrackEditorAPITests(unittest.TestCase):
    def setUp(self) -> None:
        svc._export_queue.join()
        self.tmp = Path(tempfile.mkdtemp(prefix="framelab-mt-test-"))
        self.orig_root = svc.PROJECTS_ROOT
        svc.PROJECTS_ROOT = self.tmp
        with svc._lock:
            svc._exports.clear()
        self.client = TestClient(app)

    def tearDown(self) -> None:
        svc._export_queue.join()
        svc.PROJECTS_ROOT = self.orig_root
        with svc._lock:
            svc._exports.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_validation_and_invalid_project_id(self) -> None:
        bad = self.client.get("/api/projects/BAD!")
        self.assertEqual(bad.status_code, 400)
        missing = self.client.get("/api/projects/proj-20261222-000000-abcdef")
        self.assertEqual(missing.status_code, 404)

        p = self.client.post("/api/projects", json={"name": "Bad Upload"}).json()
        pid = p["project_id"]
        res = self.client.post(f"/api/projects/{pid}/assets", files={"file": ("hack.exe", b"mz", "application/octet-stream")})
        self.assertEqual(res.status_code, 400)
        self.assertIn("Unsupported format", res.json()["detail"])

    def test_multitrack_video_image_audio_text_export_real_ffmpeg(self) -> None:
        vid = self.tmp / "base.mp4"
        img = self.tmp / "badge.png"
        aud = self.tmp / "music.wav"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=4:size=640x360:rate=15", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid)], check=True)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=#ff9900:s=200x200:d=1", "-frames:v", "1", str(img)], check=True)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=4", "-ar", "44100", str(aud)], check=True)

        # 1. Create project
        p = self.client.post("/api/projects", json={"name": "NLE E2E", "aspect_ratio": "16:9", "resolution": "720p"}).json()
        pid = p["project_id"]

        # 2. Import video, image, and audio assets
        with vid.open("rb") as f:
            av = self.client.post(f"/api/projects/{pid}/assets", files={"file": ("base.mp4", f, "video/mp4")})
        self.assertEqual(av.status_code, 201, av.text)
        with img.open("rb") as f:
            ai = self.client.post(f"/api/projects/{pid}/assets", files={"file": ("badge.png", f, "image/png")})
        self.assertEqual(ai.status_code, 201, ai.text)
        with aud.open("rb") as f:
            aa = self.client.post(f"/api/projects/{pid}/assets", files={"file": ("music.wav", f, "audio/wav")})
        self.assertEqual(aa.status_code, 201, aa.text)

        # 3. Save multi-track timeline (V1 video + V2 image overlay + A1 audio + T1 caption)
        clips = [
            {"id": "c1", "asset_id": av.json()["id"], "label": "base.mp4", "kind": "video", "track": "V1", "timeline_start": 0.0, "duration": 3.5, "source_start": 0.0, "source_end": 3.5, "transition": "fade-in", "transition_duration": 0.4},
            {"id": "c2", "asset_id": ai.json()["id"], "label": "badge.png", "kind": "image", "track": "V2", "timeline_start": 0.5, "duration": 2.0, "source_start": 0.0, "source_end": 2.0, "transition": "fade-in-out", "transition_duration": 0.3},
            {"id": "c3", "asset_id": aa.json()["id"], "label": "music.wav", "kind": "audio", "track": "A1", "timeline_start": 0.0, "duration": 3.5, "source_start": 0.0, "source_end": 3.5, "volume": 0.7, "fade_in": 0.3, "fade_out": 0.5},
            {"id": "c4", "asset_id": None, "label": "Caption", "kind": "text", "track": "T1", "timeline_start": 0.4, "duration": 2.6, "text": "FrameLab Multi-Track", "font_size": 34, "color": "#ffffff"},
        ]
        save = self.client.put(f"/api/projects/{pid}", json={"name": "NLE Saved", "clips": clips})
        self.assertEqual(save.status_code, 200, save.text)

        # 4. Reopen project and verify persistence
        reopened = self.client.get(f"/api/projects/{pid}").json()
        self.assertEqual(reopened["name"], "NLE Saved")
        self.assertEqual(len(reopened["clips"]), 4)
        self.assertEqual(len(reopened["assets"]), 3)

        # 5. Export real multi-track MP4
        exp = self.client.post(f"/api/projects/{pid}/export")
        self.assertEqual(exp.status_code, 202, exp.text)

        deadline = time.time() + 45
        st = {}
        while time.time() < deadline:
            st = self.client.get(f"/api/projects/{pid}/export").json()
            if st["status"] in {"completed", "failed"}:
                break
            time.sleep(0.4)

        self.assertEqual(st.get("status"), "completed", st)
        self.assertEqual(st["output"]["width"], 1280)
        self.assertEqual(st["output"]["height"], 720)
        self.assertAlmostEqual(st["output"]["duration"], 3.5, delta=0.35)

        pv = self.client.get(f"/api/projects/{pid}/export/preview")
        self.assertEqual(pv.status_code, 200)
        dl = self.client.get(f"/api/projects/{pid}/export/download")
        self.assertEqual(dl.status_code, 200)
        self.assertIn("attachment", dl.headers.get("content-disposition", ""))

        # 6. Delete project
        rm = self.client.delete(f"/api/projects/{pid}")
        self.assertEqual(rm.status_code, 200)


if __name__ == "__main__":
    unittest.main()

