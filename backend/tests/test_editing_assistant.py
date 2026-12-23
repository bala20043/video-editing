"""Automated tests for Phase 5: AI Editing Assistant (English & Tamil)."""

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


class EditingAssistantAPITests(unittest.TestCase):
    def setUp(self) -> None:
        mt._export_queue.join()
        self.tmp = Path(tempfile.mkdtemp(prefix="framelab-ast-test-"))
        self.orig_root = mt.PROJECTS_ROOT
        mt.PROJECTS_ROOT = self.tmp
        with mt._lock:
            mt._exports.clear()
        self.client = TestClient(app)

        # Create a seeded project with 1 video + 1 audio asset and 1 V1 clip
        vid = self.tmp / "clip.mp4"
        aud = self.tmp / "bgm.wav"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=4:size=480x270:rate=15", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid)], check=True)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=4", "-ar", "44100", str(aud)], check=True)

        p = self.client.post("/api/projects", json={"name": "Assistant Test", "aspect_ratio": "16:9", "resolution": "720p"}).json()
        self.pid = p["project_id"]
        with vid.open("rb") as f:
            self.vid_asset = self.client.post(f"/api/projects/{self.pid}/assets", files={"file": ("clip.mp4", f, "video/mp4")}).json()
        with aud.open("rb") as f:
            self.aud_asset = self.client.post(f"/api/projects/{self.pid}/assets", files={"file": ("bgm.wav", f, "audio/wav")}).json()

        self.client.put(f"/api/projects/{self.pid}", json={
            "clips": [{
                "id": "v-clip-1",
                "asset_id": self.vid_asset["id"],
                "label": "clip.mp4",
                "kind": "video",
                "track": "V1",
                "timeline_start": 0.0,
                "duration": 4.0,
                "source_start": 0.0,
                "source_end": 4.0,
                "volume": 1.0,
            }]
        })

    def tearDown(self) -> None:
        mt._export_queue.join()
        mt.PROJECTS_ROOT = self.orig_root
        with mt._lock:
            mt._exports.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _plan_and_apply(self, instruction: str, selected_clip_id: str | None = "v-clip-1", playhead: float = 0.0) -> dict:
        plan = self.client.post("/api/assistant/plan", json={
            "project_id": self.pid,
            "instruction": instruction,
            "selected_clip_id": selected_clip_id,
            "playhead": playhead,
        })
        self.assertEqual(plan.status_code, 200, plan.text)
        body = plan.json()
        self.assertTrue(body["understood"], body)
        self.assertFalse(body["cannot_complete"], body)
        applied = self.client.post("/api/assistant/apply", json={"project_id": self.pid, "operations": body["operations"]})
        self.assertEqual(applied.status_code, 200, applied.text)
        return applied.json()

    def test_options_and_plan_does_not_mutate_project(self) -> None:
        opts = self.client.get("/api/assistant/options").json()
        self.assertIn("ta", opts["supported_languages"])
        self.assertIn("add_text", opts["supported_operations"])

        # /plan must NOT modify project.json
        plan = self.client.post("/api/assistant/plan", json={"project_id": self.pid, "instruction": "add title Safe Preview"}).json()
        self.assertTrue(plan["understood"])
        proj = self.client.get(f"/api/projects/{self.pid}").json()
        self.assertEqual(len(proj["clips"]), 1)

    def test_ambiguous_command_returns_cannot_complete(self) -> None:
        res = self.client.post("/api/assistant/plan", json={"project_id": self.pid, "instruction": "make it look totally magical"}).json()
        self.assertFalse(res["understood"])
        self.assertTrue(res["cannot_complete"])
        self.assertEqual(res["operations"], [])

    def test_all_english_operations(self) -> None:
        # 1. Add title (T2)
        p = self._plan_and_apply("add title Hello FrameLab")
        self.assertTrue(any(c["track"] == "T2" and c["text"] == "Hello FrameLab" for c in p["clips"]))
        # 2. Add caption (T1)
        p = self._plan_and_apply("add caption Intro line")
        self.assertTrue(any(c["track"] == "T1" and c["text"] == "Intro line" for c in p["clips"]))
        # 3. Add background music (A2)
        p = self._plan_and_apply("add background music")
        self.assertTrue(any(c["track"] == "A2" for c in p["clips"]))
        # 4. Volume 50%
        p = self._plan_and_apply("set volume to 50%", selected_clip_id="v-clip-1")
        v1 = next(c for c in p["clips"] if c["id"] == "v-clip-1")
        self.assertEqual(v1["volume"], 0.5)
        # 5. Fade in out transition
        p = self._plan_and_apply("fade in out 0.4s", selected_clip_id="v-clip-1")
        v1 = next(c for c in p["clips"] if c["id"] == "v-clip-1")
        self.assertEqual(v1["transition"], "fade-in-out")
        # 6. Trim clip 1 to 3s
        p = self._plan_and_apply("trim clip 1 to 3s", selected_clip_id="v-clip-1")
        v1 = next(c for c in p["clips"] if c["id"] == "v-clip-1")
        self.assertEqual(v1["duration"], 3.0)
        # 7. Split clip 1 at 1.5s
        before = len(p["clips"])
        p = self._plan_and_apply("split clip 1 at 1.5s", selected_clip_id="v-clip-1")
        self.assertEqual(len(p["clips"]), before + 1)
        # 8. Move clip 1 to 0.5s
        p = self._plan_and_apply("move clip 1 to 0.5s", selected_clip_id="v-clip-1")
        v1 = next(c for c in p["clips"] if c["id"] == "v-clip-1")
        self.assertEqual(v1["timeline_start"], 0.5)
        # 9. Change track to V2
        p = self._plan_and_apply("move clip 1 to V2", selected_clip_id="v-clip-1")
        v1 = next(c for c in p["clips"] if c["id"] == "v-clip-1")
        self.assertEqual(v1["track"], "V2")
        # 10. Duplicate clip 1
        before = len(p["clips"])
        p = self._plan_and_apply("duplicate clip 1", selected_clip_id="v-clip-1")
        self.assertEqual(len(p["clips"]), before + 1)
        # 11. Delete clip 1
        before = len(p["clips"])
        p = self._plan_and_apply("delete clip 1", selected_clip_id="v-clip-1")
        self.assertEqual(len(p["clips"]), before - 1)

    def test_tamil_instructions_and_real_export(self) -> None:
        p = self._plan_and_apply("தலைப்பு வணக்கம் பிரேம்லேப்")
        self.assertTrue(any(c["track"] == "T2" and "வணக்கம்" in c["text"] for c in p["clips"]))
        p = self._plan_and_apply("ஒலி 50%", selected_clip_id="v-clip-1")
        v1 = next(c for c in p["clips"] if c["id"] == "v-clip-1")
        self.assertEqual(v1["volume"], 0.5)

        exp = self.client.post(f"/api/projects/{self.pid}/export")
        self.assertEqual(exp.status_code, 202)
        deadline = time.time() + 40
        st = {}
        while time.time() < deadline:
            st = self.client.get(f"/api/projects/{self.pid}/export").json()
            if st["status"] in {"completed", "failed"}:
                break
            time.sleep(0.4)
        self.assertEqual(st.get("status"), "completed", st)


if __name__ == "__main__":
    unittest.main()

