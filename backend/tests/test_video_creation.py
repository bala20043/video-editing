"""Automated unit & API tests for the FrameLab AI Video Creation backend.

Expensive operations (Edge TTS, Motion Educator rendering, FFmpeg muxing)
are mocked here. Run real end-to-end rendering separately against the live app.

Run from backend/:
    python -m unittest tests/test_video_creation.py -v
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from app.main import app
from app.services import video_creation as svc


class VideoCreationAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="framelab-test-"))
        self.orig_generated_root = svc.GENERATED_ROOT
        svc.GENERATED_ROOT = self.tmp_dir
        with svc._jobs_lock:
            svc._jobs.clear()
            svc._pending_order.clear()
        self.client = TestClient(app)

    def tearDown(self) -> None:
        svc.GENERATED_ROOT = self.orig_generated_root
        with svc._jobs_lock:
            svc._jobs.clear()
            svc._pending_order.clear()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_health_and_options(self) -> None:
        res = self.client.get("/health")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["status"], "healthy")

        opts = self.client.get("/api/video-creation/options")
        self.assertEqual(opts.status_code, 200)
        body = opts.json()
        self.assertEqual(body["engine"], "motion-educator")
        self.assertEqual(body["max_concurrent_jobs"], 1)
        self.assertIn("engine_health", body)
        self.assertTrue(any(v["id"] == "ta-IN-PallaviNeural" for v in body["voices"]))
        self.assertTrue(any(v["id"] == "en-US-AriaNeural" for v in body["voices"]))

    def test_narration_replaces_output_only_after_valid_audio_is_verified(self) -> None:
        class FakeCommunicate:
            def __init__(self, text: str, voice: str) -> None:
                self.voice = voice

            async def save(self, output: str) -> None:
                Path(output).write_bytes(b"verified-audio")

        target = self.tmp_dir / "narration.mp3"
        fake_edge_tts = types.SimpleNamespace(Communicate=FakeCommunicate)
        with mock.patch.dict(sys.modules, {"edge_tts": fake_edge_tts}), mock.patch.object(svc, "_probe_duration", return_value=3.25):
            duration = svc._generate_narration("தமிழ் narration", "ta-IN-PallaviNeural", target)
        self.assertEqual(duration, 3.25)
        self.assertEqual(target.read_bytes(), b"verified-audio")
        self.assertFalse((self.tmp_dir / "narration.partial.mp3").exists())

    def test_failed_narration_removes_empty_or_stale_audio_and_names_voice(self) -> None:
        class EmptyCommunicate:
            def __init__(self, text: str, voice: str) -> None:
                self.voice = voice

            async def save(self, output: str) -> None:
                Path(output).write_bytes(b"")

        target = self.tmp_dir / "narration.mp3"
        target.write_bytes(b"stale previous audio")
        fake_edge_tts = types.SimpleNamespace(Communicate=EmptyCommunicate)
        with mock.patch.dict(sys.modules, {"edge_tts": fake_edge_tts}):
            with self.assertRaisesRegex(RuntimeError, "ta-IN-ValluvarNeural.*internet connection"):
                svc._generate_narration("தமிழ் narration", "ta-IN-ValluvarNeural", target)
        self.assertFalse(target.exists())
        self.assertFalse((self.tmp_dir / "narration.partial.mp3").exists())

    def test_draft_script_without_api_key_is_honest_503(self) -> None:
        env = {k: v for k, v in os.environ.items() if k not in {"GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY"}}
        with mock.patch.dict(os.environ, env, clear=True):
            res = self.client.post(
                "/api/video-creation/draft-script",
                json={"topic": "How GPS works", "language": "en", "target_duration_sec": 30},
            )
        self.assertEqual(res.status_code, 503)
        self.assertIn("No AI script provider", res.json()["detail"])

    def test_draft_script_with_mocked_gemini(self) -> None:
        fake_resp = mock.Mock(status_code=200)
        fake_resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "GPS uses satellites in orbit to measure your distance."}]}}]
        }
        fake_client = mock.MagicMock()
        fake_client.__enter__.return_value.post.return_value = fake_resp

        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}, clear=False):
            with mock.patch("app.services.video_creation.httpx.Client", return_value=fake_client):
                res = self.client.post(
                    "/api/video-creation/draft-script",
                    json={"topic": "How GPS works", "language": "en", "target_duration_sec": 20},
                )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["provider"], "gemini")
        self.assertIn("GPS uses satellites", res.json()["script"])

    def test_duration_bounds_are_validated(self) -> None:
        too_short = self.client.post(
            "/api/video-creation/draft-script",
            json={"topic": "A topic", "target_duration_sec": 14},
        )
        too_long = self.client.post(
            "/api/video-creation/draft-script",
            json={"topic": "A topic", "target_duration_sec": 601},
        )
        self.assertEqual(too_short.status_code, 422)
        self.assertEqual(too_long.status_code, 422)

    def test_job_endpoint_passes_selected_duration_to_service(self) -> None:
        with mock.patch.object(svc, "create_job", return_value={"job_id": "duration-test", "status": "queued"}) as create:
            response = self.client.post(
                "/api/video-creation/jobs",
                data={
                    "topic": "Long form topic", "script": "Narration for the selected length.",
                    "language": "en", "voice": "en-US-AriaNeural", "template": "glass",
                    "target_duration_sec": "300",
                },
            )
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(create.call_args.kwargs["target_duration_sec"], 300)

    def test_invalid_job_id_and_missing_job(self) -> None:
        bad = self.client.get("/api/video-creation/jobs/..%2Fsecret")
        self.assertIn(bad.status_code, (400, 404))

        bad2 = self.client.get("/api/video-creation/jobs/BAD!")
        self.assertEqual(bad2.status_code, 400)

        missing = self.client.get("/api/video-creation/jobs/20261222-000000-abcdef")
        self.assertEqual(missing.status_code, 404)

    def test_validation_rejects_mismatched_voice_and_bad_aspect(self) -> None:
        res = self.client.post(
            "/api/video-creation/jobs",
            data={
                "topic": "Test",
                "script": "Hello world",
                "aspect_ratio": "16:9",
                "language": "ta",
                "voice": "en-US-AriaNeural",
                "template": "glass",
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("does not match language", res.json()["detail"])

        res2 = self.client.post(
            "/api/video-creation/jobs",
            data={
                "topic": "Test",
                "script": "Hello world",
                "aspect_ratio": "4:3",
                "language": "en",
                "voice": "en-US-AriaNeural",
                "template": "glass",
            },
        )
        self.assertEqual(res2.status_code, 400)
        self.assertIn("aspect ratio", res2.json()["detail"].lower())

    def test_upload_validation_extension_empty_and_size_limit(self) -> None:
        bad_ext = self.client.post(
            "/api/video-creation/jobs",
            data={
                "topic": "Test",
                "script": "Hello",
                "language": "en",
                "voice": "en-US-AriaNeural",
                "template": "glass",
            },
            files={"media": ("script.exe", b"mz", "application/octet-stream")},
        )
        self.assertEqual(bad_ext.status_code, 400)
        self.assertIn("Unsupported media file type", bad_ext.json()["detail"])

        empty = self.client.post(
            "/api/video-creation/jobs",
            data={
                "topic": "Test",
                "script": "Hello",
                "language": "en",
                "voice": "en-US-AriaNeural",
                "template": "glass",
            },
            files={"media": ("photo.png", b"", "image/png")},
        )
        self.assertEqual(empty.status_code, 400)
        self.assertIn("empty", empty.json()["detail"].lower())

        with mock.patch.object(svc, "MAX_MEDIA_BYTES", 5):
            oversized = self.client.post(
                "/api/video-creation/jobs",
                data={
                    "topic": "Test",
                    "script": "Hello",
                    "language": "en",
                    "voice": "en-US-AriaNeural",
                    "template": "glass",
                },
                files={"media": ("big.png", b"0123456789", "image/png")},
            )
        self.assertEqual(oversized.status_code, 400)
        self.assertIn("limit", oversized.json()["detail"].lower())

    def test_pipeline_success_and_download_with_mocks(self) -> None:
        def fake_tts(text: str, voice: str, out_mp3: Path) -> float:
            out_mp3.write_bytes(b"fake-mp3")
            return 4.0

        def fake_render(job_id: str, job_dir: Path, total_dur: float) -> Path:
            pic = job_dir / "out" / "picture.mp4"
            pic.parent.mkdir(parents=True, exist_ok=True)
            pic.write_bytes(b"fake-picture")
            return pic

        def fake_mux(job_id: str, picture: Path, voice_mp3: Path, out_mp4: Path, target_dur: float, include_music: bool) -> None:
            out_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")

        fake_probe = {
            "format": {"duration": "4.8", "size": "12"},
            "streams": [{"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080}],
        }

        with (
            mock.patch.object(svc, "check_engine_health", return_value={"available": True, "missing": [], "message": "ok", "checks": {}, "music_available": False}),
            mock.patch.object(svc, "_generate_narration", side_effect=fake_tts),
            mock.patch.object(svc, "_run_render", side_effect=fake_render),
            mock.patch.object(svc, "_mux_final_video", side_effect=fake_mux),
            mock.patch.object(svc, "_probe_media", return_value=fake_probe),
        ):
            job = svc.create_job(
                topic="Unit Test Video",
                script="This is a mocked pipeline test.",
                aspect_ratio="16:9",
                language="en",
                voice="en-US-AriaNeural",
                template="glass",
                target_duration_sec=60,
                enqueue=False,
            )
            svc._run_pipeline(job["job_id"])

        res = self.client.get(f"/api/video-creation/jobs/{job['job_id']}")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["status"], "completed")
        self.assertEqual(data["progress"], 100)
        self.assertEqual(data["output"]["width"], 1920)
        self.assertEqual(data["output"]["requested_duration_sec"], 60)
        self.assertAlmostEqual(data["output"]["duration_difference_sec"], -55.2)

        prev = self.client.get(f"/api/video-creation/jobs/{job['job_id']}/preview")
        self.assertEqual(prev.status_code, 200)
        self.assertEqual(prev.headers["content-type"], "video/mp4")

        dl = self.client.get(f"/api/video-creation/jobs/{job['job_id']}/download")
        self.assertEqual(dl.status_code, 200)
        self.assertIn("attachment", dl.headers.get("content-disposition", ""))

    def test_pipeline_failure_records_error(self) -> None:
        with (
            mock.patch.object(svc, "check_engine_health", return_value={"available": True, "missing": [], "message": "ok", "checks": {}, "music_available": False}),
            mock.patch.object(svc, "_generate_narration", side_effect=RuntimeError("TTS network down")),
        ):
            job = svc.create_job(
                topic="Fail Test",
                script="Will fail.",
                aspect_ratio="16:9",
                language="en",
                voice="en-US-AriaNeural",
                template="glass",
                enqueue=False,
            )
            svc._run_pipeline(job["job_id"])

        res = self.client.get(f"/api/video-creation/jobs/{job['job_id']}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["status"], "failed")
        self.assertIn("TTS network down", res.json()["error"])

    def test_stale_interrupted_job_marked_failed(self) -> None:
        job_id = "20261222-111111-deadbe"
        job_dir = self.tmp_dir / job_id
        job_dir.mkdir(parents=True)
        (job_dir / "job.json").write_text(
            json.dumps({
                "job_id": job_id,
                "status": "running",
                "progress": 45,
                "stage": "Rendering",
                "error": None,
                "created_at": "2026-12-22T00:00:00+00:00",
                "updated_at": "2026-12-22T00:00:00+00:00",
                "params": {"topic": "Old"},
                "output": None,
                "logs": [],
            }),
            encoding="utf-8",
        )
        res = self.client.get(f"/api/video-creation/jobs/{job_id}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["status"], "failed")
        self.assertIn("interrupted", res.json()["error"].lower())

    def test_total_upload_limit_rejected(self) -> None:
        with mock.patch.object(svc, "MAX_MEDIA_BYTES", 10), mock.patch.object(svc, "MAX_TOTAL_MEDIA_BYTES", 12):
            res = self.client.post(
                "/api/video-creation/jobs",
                data={
                    "topic": "Total Limit Test",
                    "script": "Hello world",
                    "language": "en",
                    "voice": "en-US-AriaNeural",
                    "template": "glass",
                },
                files=[
                    ("media", ("a.png", b"1234567", "image/png")),
                    ("media", ("b.png", b"1234567", "image/png")),
                ],
            )
        self.assertEqual(res.status_code, 400)
        self.assertIn("150 mb", res.json()["detail"].lower())

    def test_missing_engine_returns_503_with_message(self) -> None:
        missing_health = {
            "available": False,
            "checks": {"render_script": False, "node_playwright": False},
            "missing": ["render_script", "node_playwright"],
            "message": "Missing required components: render_script, node_playwright. See README.md for setup instructions.",
            "music_available": False,
        }
        with mock.patch.object(svc, "check_engine_health", return_value=missing_health):
            opts = self.client.get("/api/video-creation/options")
            self.assertEqual(opts.status_code, 200)
            self.assertFalse(opts.json()["engine_available"])
            self.assertIn("render_script", opts.json()["engine_health"]["missing"])

            res = self.client.post(
                "/api/video-creation/jobs",
                data={
                    "topic": "No Engine",
                    "script": "Hello",
                    "language": "en",
                    "voice": "en-US-AriaNeural",
                    "template": "glass",
                },
            )
        self.assertEqual(res.status_code, 503)
        self.assertIn("Missing required components", res.json()["detail"])

    def test_failed_render_records_error(self) -> None:
        def fake_tts(text: str, voice: str, out_mp3: Path) -> float:
            out_mp3.write_bytes(b"fake-mp3")
            return 3.0

        with (
            mock.patch.object(svc, "check_engine_health", return_value={"available": True, "missing": [], "message": "ok", "checks": {}, "music_available": False}),
            mock.patch.object(svc, "_generate_narration", side_effect=fake_tts),
            mock.patch.object(svc, "_run_render", side_effect=RuntimeError("Motion Educator render failed (exit code 1).")),
        ):
            job = svc.create_job(
                topic="Render Fail",
                script="Will fail during render.",
                aspect_ratio="16:9",
                language="en",
                voice="en-US-AriaNeural",
                template="glass",
                enqueue=False,
            )
            svc._run_pipeline(job["job_id"])

        res = self.client.get(f"/api/video-creation/jobs/{job['job_id']}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["status"], "failed")
        self.assertIn("render failed", res.json()["error"].lower())

    def test_sequential_job_queue_runs_fifo_with_max_concurrency_one(self) -> None:
        import threading
        import time

        active = 0
        max_active = 0
        order: list[str] = []
        guard = threading.Lock()
        done = threading.Event()

        def fake_pipeline(job_id: str) -> None:
            nonlocal active, max_active
            with guard:
                active += 1
                max_active = max(max_active, active)
                order.append(job_id)
            time.sleep(0.08)
            with guard:
                active -= 1
                svc._update_job(job_id, status="completed", progress=100, stage="Completed")
                if len(order) == 2:
                    done.set()

        fake_health = {"available": True, "missing": [], "message": "ok", "checks": {}, "music_available": False}
        with (
            mock.patch.object(svc, "check_engine_health", return_value=fake_health),
            mock.patch.object(svc, "_run_pipeline", side_effect=fake_pipeline),
        ):
            j1 = svc.create_job(
                topic="First", script="One", aspect_ratio="16:9", language="en",
                voice="en-US-AriaNeural", template="glass", enqueue=True,
            )
            j2 = svc.create_job(
                topic="Second", script="Two", aspect_ratio="16:9", language="en",
                voice="en-US-AriaNeural", template="glass", enqueue=True,
            )
            self.assertTrue(done.wait(timeout=5.0), "Sequential queue did not finish both jobs in time")

        self.assertEqual(max_active, 1)
        self.assertEqual(order, [j1["job_id"], j2["job_id"]])

    def test_extract_video_frames_rejects_corrupt_video(self) -> None:
        bad_vid = self.tmp_dir / "corrupt.mp4"
        bad_vid.write_bytes(b"not-a-real-mp4-file")
        with self.assertRaises(ValueError):
            svc._extract_video_frames(bad_vid, self.tmp_dir, "bad", count=1)


if __name__ == "__main__":
    unittest.main()

