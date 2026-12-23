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
from app.services import style_editing as se


class AutoEditingAPITests(unittest.TestCase):
    def setUp(self) -> None:
        mt._export_queue.join()
        self.tmp = Path(tempfile.mkdtemp(prefix="framelab-auto-test-"))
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

    def test_omitted_mode_and_target_defaults_to_full_video(self) -> None:
        vid = self.tmp / "default-full.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
            "testsrc=duration=4:size=320x180:rate=10", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid),
        ], check=True)
        with vid.open("rb") as f:
            response = self.client.post(
                "/api/auto-edit/jobs",
                data={"include_title": "false"},
                files={"raw_videos": ("default-full.mp4", f, "video/mp4")},
            )
        self.assertEqual(response.status_code, 202, response.text)
        data = response.json()
        self.assertEqual(data["edit_mode"], "full")
        self.assertIsNone(data["requested_duration"])
        self.assertAlmostEqual(data["original_duration"], 4.0, delta=0.25)
        self.assertAlmostEqual(data["actual_duration"], 4.0, delta=0.25)

    def test_selected_duration_mode_requires_valid_target(self) -> None:
        vid = self.tmp / "duration-validation.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
            "testsrc=duration=4:size=320x180:rate=10", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid),
        ], check=True)
        with vid.open("rb") as f:
            missing = self.client.post(
                "/api/auto-edit/jobs",
                data={"edit_mode": "duration"},
                files={"raw_videos": ("duration-validation.mp4", f, "video/mp4")},
            )
        self.assertEqual(missing.status_code, 400, missing.text)
        self.assertIn("requires a target", missing.json()["detail"])
        with vid.open("rb") as f:
            too_short = self.client.post(
                "/api/auto-edit/jobs",
                data={"edit_mode": "duration", "target_duration": "2"},
                files={"raw_videos": ("duration-validation.mp4", f, "video/mp4")},
            )
        self.assertEqual(too_short.status_code, 422, too_short.text)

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
                    "edit_mode": "duration",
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
        self.assertEqual(data["edit_mode"], "duration")
        self.assertAlmostEqual(data["requested_duration"], 3.0)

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

    def test_full_and_custom_range_modes_keep_correct_source_duration(self) -> None:
        vid = self.tmp / "range-source.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
            "testsrc=duration=6:size=480x270:rate=15", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid),
        ], check=True)
        with vid.open("rb") as f:
            full = self.client.post(
                "/api/auto-edit/jobs",
                data={"edit_mode": "full", "include_title": "false"},
                files={"raw_videos": ("range-source.mp4", f, "video/mp4")},
            )
        self.assertEqual(full.status_code, 202, full.text)
        self.assertEqual(full.json()["edit_mode"], "full")
        self.assertIsNone(full.json()["requested_duration"])
        self.assertAlmostEqual(full.json()["original_duration"], 6.0, delta=0.25)
        self.assertAlmostEqual(full.json()["actual_duration"], 6.0, delta=0.25)
        full_pid = full.json()["project_id"]
        self.assertEqual(len(self.client.get(f"/api/projects/{full_pid}").json()["undo_stack"]), 1)
        undone = self.client.post(f"/api/projects/{full_pid}/history/undo").json()
        self.assertEqual(undone["clips"], [])
        redone = self.client.post(f"/api/projects/{full_pid}/history/redo").json()
        self.assertGreater(len(redone["clips"]), 0)

        with vid.open("rb") as f:
            res = self.client.post(
                "/api/auto-edit/jobs",
                data={"edit_mode": "range", "source_start": "1.0", "source_end": "4.0", "include_title": "false"},
                files={"raw_videos": ("range-source.mp4", f, "video/mp4")},
            )
        self.assertEqual(res.status_code, 202, res.text)
        data = res.json()
        self.assertEqual(data["edit_mode"], "range")
        self.assertEqual(data["source_range"], {"start": 1.0, "end": 4.0})
        self.assertEqual(data["analysis"][0]["source_start"], 1.0)
        self.assertEqual(data["analysis"][0]["source_end"], 4.0)
        self.assertAlmostEqual(data["actual_duration"], 3.0, delta=0.25)
        project = self.client.get(f"/api/projects/{data['project_id']}").json()
        video_clip = next(c for c in project["clips"] if c["track"] == "V1")
        self.assertAlmostEqual(video_clip["source_start"], 1.0, delta=0.1)
        self.assertAlmostEqual(video_clip["source_end"], 4.0, delta=0.1)

        with vid.open("rb") as f:
            invalid = self.client.post(
                "/api/auto-edit/jobs",
                data={"edit_mode": "range", "source_start": "2", "source_end": "7"},
                files={"raw_videos": ("range-source.mp4", f, "video/mp4")},
            )
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("exceeds", invalid.json()["detail"])

    def test_full_mode_preserves_valid_short_non_black_spans(self) -> None:
        vid = self.tmp / "short-valid-span.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=black:s=320x180:r=15:d=1.5",
            "-f", "lavfi", "-i", "testsrc=duration=0.3:size=320x180:rate=15",
            "-f", "lavfi", "-i", "color=c=black:s=320x180:r=15:d=1.5",
            "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]", "-map", "[v]",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid),
        ], check=True)
        with vid.open("rb") as f:
            response = self.client.post(
                "/api/auto-edit/jobs",
                data={"edit_mode": "full", "include_title": "false"},
                files={"raw_videos": ("short-valid-span.mp4", f, "video/mp4")},
            )
        self.assertEqual(response.status_code, 202, response.text)
        clips = response.json()["selected_clips"]
        self.assertTrue(any(0.2 <= clip["duration"] < 0.4 for clip in clips), clips)

    def test_long_source_scoring_visits_chunks_after_first_minute(self) -> None:
        vid = self.tmp / "over-one-minute.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
            "testsrc=duration=68:size=320x180:rate=10", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid),
        ], check=True)
        windows = se._score_video_windows(vid, 68.0, 2.8)
        self.assertTrue(any(window["start"] >= 60.0 for window in windows), windows[-5:])
        self.assertGreater(windows[-1]["end"], 67.0)


if __name__ == "__main__":
    unittest.main()

