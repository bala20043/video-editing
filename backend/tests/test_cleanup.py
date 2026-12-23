"""Automated tests for FrameLab Phase F: Safe Automatic Temporary-File Cleanup."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from app.services import cleanup as cu

UID_A = "11111111-1111-4111-8111-111111111111"
UID_B = "22222222-2222-4222-8222-222222222222"
PID_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


def _make_valid_mp4(dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=#111827:s=320x180:r=15:d=1.0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            str(dest),
        ],
        check=True,
    )


def _seed_job(root: Path, job_id: str, status: str, updated_at: datetime | None = None, valid_final: bool = True) -> Path:
    jdir = root / job_id
    (jdir / "out" / "frames").mkdir(parents=True, exist_ok=True)
    (jdir / "media").mkdir(parents=True, exist_ok=True)
    (jdir / "voice").mkdir(parents=True, exist_ok=True)
    (jdir / ".txt").mkdir(parents=True, exist_ok=True)

    # Permanent files
    (jdir / "job.json").write_text(json.dumps({
        "job_id": job_id,
        "status": status,
        "updated_at": (updated_at or datetime.now(timezone.utc)).isoformat(),
    }), encoding="utf-8")
    (jdir / "storyboard.json").write_text('{"shots":[]}', encoding="utf-8")
    (jdir / "index.html").write_text("<html></html>", encoding="utf-8")
    (jdir / "film.css").write_text("body{}", encoding="utf-8")
    (jdir / "film.js").write_text("console.log('ok')", encoding="utf-8")
    (jdir / "media" / "earth.png").write_bytes(b"png-bytes")
    (jdir / "voice" / "narration.mp3").write_bytes(b"mp3-bytes")
    if valid_final:
        _make_valid_mp4(jdir / "out" / "final.mp4")

    # Temporary artifacts
    (jdir / "out" / "picture.mp4").write_bytes(b"temp-picture")
    (jdir / "out" / "frames" / "f0001.png").write_bytes(b"frame1")
    (jdir / "out" / "encode.part").write_bytes(b"part")
    (jdir / "voice" / "chunk.tmp").write_bytes(b"tmp")
    (jdir / ".txt" / "t0.txt").write_text("temp", encoding="utf-8")
    return jdir


class _FakeCloudBucket:
    def __init__(self) -> None:
        self.removed: list[str] = []

    def remove(self, paths: list[str]) -> list[str]:
        self.removed.extend(paths)
        return paths


class _FakeQuery:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = list(rows)

    def select(self, *_args) -> _FakeQuery:
        return self

    def eq(self, col: str, val: str) -> _FakeQuery:
        self._rows = [r for r in self._rows if str(r.get(col)) == str(val)]
        return self

    def limit(self, n: int) -> _FakeQuery:
        self._rows = self._rows[:n]
        return self

    def execute(self) -> SimpleNamespace:
        return SimpleNamespace(data=self._rows)


class _FakeCloudClient:
    def __init__(self, projects: list[dict]) -> None:
        self._projects = projects
        self.bucket = _FakeCloudBucket()
        self.storage = SimpleNamespace(from_=lambda _name: self.bucket)

    def table(self, name: str) -> _FakeQuery:
        assert name == "projects"
        return _FakeQuery(self._projects)


class CleanupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="framelab-p9f-test-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_successful_export_cleans_temps_and_preserves_permanent_files(self) -> None:
        jid = "20261223-120000-ok1234"
        jdir = _seed_job(self.tmp, jid, "completed", valid_final=True)

        res = cu.cleanup_local_job(jid, generated_root=self.tmp)
        self.assertEqual(res["status"], "completed")
        self.assertTrue(res["verified_export"]["valid"])
        self.assertGreater(res["bytes_freed"], 0)

        # Temporary artifacts deleted
        self.assertFalse((jdir / "out" / "picture.mp4").exists())
        self.assertFalse((jdir / "out" / "frames").exists())
        self.assertFalse((jdir / "out" / "encode.part").exists())
        self.assertFalse((jdir / "voice" / "chunk.tmp").exists())
        self.assertFalse((jdir / ".txt").exists())

        # Permanent files preserved
        for perm in (
            "job.json", "storyboard.json", "index.html", "film.css", "film.js",
            "media/earth.png", "voice/narration.mp3", "out/final.mp4",
        ):
            self.assertTrue((jdir / perm).exists(), f"Permanent file missing: {perm}")

        # Idempotent second run
        res2 = cu.cleanup_local_job(jid, generated_root=self.tmp)
        self.assertEqual(res2["status"], "completed")
        self.assertEqual(res2["deleted"], [])
        self.assertEqual(res2["errors"], [])

    def test_invalid_or_empty_export_preserves_temps(self) -> None:
        jid = "20261223-120001-badmp4"
        jdir = _seed_job(self.tmp, jid, "completed", valid_final=False)
        (jdir / "out" / "final.mp4").write_bytes(b"")  # 0-byte corrupt output

        res = cu.cleanup_local_job(jid, generated_root=self.tmp)
        self.assertEqual(res["status"], "skipped")
        self.assertFalse(res["verified_export"]["valid"])
        self.assertTrue((jdir / "out" / "picture.mp4").exists())
        self.assertTrue((jdir / "out" / "frames" / "f0001.png").exists())

    def test_failed_and_interrupted_jobs_preserve_temps(self) -> None:
        for idx, st in enumerate(("failed", "running", "queued")):
            jid = f"20261223-12001{idx}-st{st[:3]}"
            jdir = _seed_job(self.tmp, jid, st, valid_final=False)
            res = cu.cleanup_local_job(jid, generated_root=self.tmp)
            self.assertEqual(res["status"], "skipped")
            self.assertTrue((jdir / "out" / "picture.mp4").exists())

    def test_abandoned_job_retention_policy(self) -> None:
        now = datetime.now(timezone.utc)
        old_jdir = _seed_job(self.tmp, "20261220-100000-oldjob", "failed", updated_at=now - timedelta(hours=30), valid_final=False)
        new_jdir = _seed_job(self.tmp, "20261223-110000-newjob", "failed", updated_at=now - timedelta(hours=2), valid_final=False)

        results = cu.cleanup_abandoned_local_jobs(generated_root=self.tmp, retention_hours=24, now=now)
        self.assertEqual([r["job_id"] for r in results], ["20261220-100000-oldjob"])
        # Old job temps removed, permanent files preserved
        self.assertFalse((old_jdir / "out" / "picture.mp4").exists())
        self.assertTrue((old_jdir / "storyboard.json").exists())
        self.assertTrue((old_jdir / "media" / "earth.png").exists())
        # Recent failed job untouched
        self.assertTrue((new_jdir / "out" / "picture.mp4").exists())

    def test_cloud_cleanup_enforces_bucket_ownership_and_verification(self) -> None:
        client = _FakeCloudClient([{"id": PID_A, "user_id": UID_A, "title": "Film", "status": "completed"}])
        valid_path = f"{UID_A}/{PID_A}/job1/picture.mp4"
        evil_path = f"{UID_B}/{PID_A}/job1/picture.mp4"

        # Wrong bucket rejected
        with self.assertRaises(ValueError):
            cu.cleanup_cloud_temporary_renders(client, user_id=UID_A, project_id=PID_A, job_id="j1", object_paths=[valid_path], export_verified=True, bucket="source-media")

        # Non-owner rejected
        with self.assertRaises(PermissionError):
            cu.cleanup_cloud_temporary_renders(client, user_id=UID_B, project_id=PID_A, job_id="j1", object_paths=[valid_path], export_verified=True)

        # Unverified export skips deletion
        skip = cu.cleanup_cloud_temporary_renders(client, user_id=UID_A, project_id=PID_A, job_id="j1", object_paths=[valid_path], export_verified=False)
        self.assertEqual(skip["status"], "skipped")
        self.assertEqual(client.bucket.removed, [])

        # Owner with verified export deletes only scoped path
        ok = cu.cleanup_cloud_temporary_renders(client, user_id=UID_A, project_id=PID_A, job_id="j1", object_paths=[valid_path, evil_path], export_verified=True)
        self.assertEqual(ok["status"], "completed")
        self.assertEqual(ok["deleted"], [valid_path])
        self.assertEqual(len(ok["skipped"]), 1)

    def test_retention_env_override(self) -> None:
        self.assertEqual(cu.get_retention_hours({}), 24.0)
        self.assertEqual(cu.get_retention_hours({"FRAMELAB_TEMP_RETENTION_HOURS": "72"}), 72.0)
        self.assertEqual(cu.get_retention_hours({"FRAMELAB_TEMP_RETENTION_HOURS": "0"}), 1.0)


if __name__ == "__main__":
    unittest.main()

