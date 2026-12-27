"""Tests for Phase 5 multitrack timeline operations, validation & media integrity."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_p5_tl_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app.main import app  # noqa: E402


def _make_mp4(dest: Path, dur: float = 4.0) -> Path:
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg required")
    subprocess.run(
        [
            ff, "-y",
            "-f", "lavfi", "-i", f"color=c=#228855:s=320x180:d={dur}:r=24",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={dur}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(dest),
        ],
        capture_output=True, check=True, timeout=30,
    )
    return dest


class TestPhase5Timeline(unittest.TestCase):
    client: TestClient
    sample_mp4: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.sample_mp4 = _make_mp4(_TEMP_ROOT / "tl_src.mp4", 4.0)
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        _TEMP_DIR.cleanup()

    def _create_with_media(self) -> tuple[str, str, str]:
        r = self.client.post("/api/v1/projects", json={"name": "Timeline Ops"})
        pid = r.json()["id"]
        with self.sample_mp4.open("rb") as fh:
            ru = self.client.post(
                f"/api/v1/projects/{pid}/media",
                data={"role": "raw"},
                files={"file": ("tl_src.mp4", fh, "video/mp4")},
            )
        aid = ru.json()["id"]
        raw_files = list((config.PROJECTS_ROOT / pid / "raw").iterdir())
        sha = hashlib.sha256(raw_files[0].read_bytes()).hexdigest()
        return pid, aid, sha

    def test_01_tracks_add_update_reorder_delete(self) -> None:
        pid, _, _ = self._create_with_media()
        r_tl = self.client.get(f"/api/v1/timeline/{pid}")
        self.assertEqual(r_tl.status_code, 200)
        init_count = len(r_tl.json()["tracks"])

        r_add = self.client.post(
            f"/api/v1/timeline/{pid}/tracks",
            json={"name": "SFX Extra", "track_type": "audio", "allow_overlap": True},
        )
        self.assertEqual(r_add.status_code, 201)
        tid = r_add.json()["track"]["id"]

        r_patch = self.client.patch(
            f"/api/v1/timeline/{pid}/tracks/{tid}",
            json={"name": "SFX Renamed", "muted": True, "solo": True, "order_index": 0},
        )
        self.assertEqual(r_patch.status_code, 200)
        self.assertEqual(r_patch.json()["track"]["name"], "SFX Renamed")
        self.assertTrue(r_patch.json()["track"]["muted"])
        self.assertEqual(r_patch.json()["track"]["order_index"], 0)

        r_del = self.client.delete(f"/api/v1/timeline/{pid}/tracks/{tid}")
        self.assertEqual(r_del.status_code, 200)
        self.assertEqual(len(r_del.json()["tracks"]), init_count)

    def test_02_clip_add_move_trim_speed_split_delete_and_integrity(self) -> None:
        pid, aid, orig_sha = self._create_with_media()

        # Add clip on V1 (0..4000ms)
        r_c = self.client.post(
            f"/api/v1/timeline/{pid}/clips",
            json={"track_id": "V1", "media_asset_id": aid, "source_in_ms": 0, "source_out_ms": 4000, "timeline_start_ms": 0},
        )
        self.assertEqual(r_c.status_code, 201, r_c.text)
        cid = r_c.json()["clip"]["id"]

        # Disallow overlap on V1 (allow_overlap=False)
        r_ov = self.client.post(
            f"/api/v1/timeline/{pid}/clips",
            json={"track_id": "V1", "media_asset_id": aid, "source_in_ms": 0, "source_out_ms": 2000, "timeline_start_ms": 1000},
        )
        self.assertEqual(r_ov.status_code, 400)

        # Allow overlap on V2 (allow_overlap=True)
        r_v2 = self.client.post(
            f"/api/v1/timeline/{pid}/clips",
            json={"track_id": "V2", "media_asset_id": aid, "source_in_ms": 0, "source_out_ms": 2000, "timeline_start_ms": 500},
        )
        self.assertEqual(r_v2.status_code, 201)

        # Move & trim clip on V1 + speed 2.0
        r_upd = self.client.patch(
            f"/api/v1/timeline/{pid}/clips/{cid}",
            json={"source_in_ms": 500, "source_out_ms": 3500, "timeline_start_ms": 200, "playback_speed": 2.0},
        )
        self.assertEqual(r_upd.status_code, 200, r_upd.text)
        self.assertEqual(r_upd.json()["clip"]["duration_ms"], 1500)

        # Split clip at 950ms (strictly inside [200, 1700])
        r_sp = self.client.post(
            f"/api/v1/timeline/{pid}/clips/{cid}/split",
            json={"split_at_ms": 950},
        )
        self.assertEqual(r_sp.status_code, 200, r_sp.text)
        left = r_sp.json()["left_clip"]
        right = r_sp.json()["right_clip"]
        self.assertEqual(left["duration_ms"] + right["duration_ms"], 1500)

        # Delete right half
        r_del = self.client.delete(f"/api/v1/timeline/{pid}/clips/{right['id']}")
        self.assertEqual(r_del.status_code, 200)

        # Verify original media file SHA-256 is untouched
        raw_files = list((config.PROJECTS_ROOT / pid / "raw").iterdir())
        after_sha = hashlib.sha256(raw_files[0].read_bytes()).hexdigest()
        self.assertEqual(orig_sha, after_sha)

    def test_03_validation_and_optimistic_concurrency(self) -> None:
        pid, aid, _ = self._create_with_media()
        # Missing media -> 404
        self.assertEqual(
            self.client.post(
                f"/api/v1/timeline/{pid}/clips",
                json={"track_id": "V1", "media_asset_id": "00000000-0000-4000-8000-000000000777", "source_in_ms": 0, "source_out_ms": 1000},
            ).status_code,
            404,
        )
        # Unsupported playback speed
        self.assertEqual(
            self.client.post(
                f"/api/v1/timeline/{pid}/clips",
                json={"track_id": "V1", "media_asset_id": aid, "source_in_ms": 0, "source_out_ms": 1000, "playback_speed": 10.0},
            ).status_code,
            422,
        )
        # Source out exceeds duration
        self.assertEqual(
            self.client.post(
                f"/api/v1/timeline/{pid}/clips",
                json={"track_id": "V1", "media_asset_id": aid, "source_in_ms": 0, "source_out_ms": 99000},
            ).status_code,
            400,
        )
        # Optimistic concurrency version conflict -> 409
        tl = self.client.get(f"/api/v1/timeline/{pid}").json()
        r_conflict = self.client.post(
            f"/api/v1/timeline/{pid}/clips",
            json={"track_id": "V1", "media_asset_id": aid, "source_in_ms": 0, "source_out_ms": 1000, "expected_version": tl["version"] + 99},
        )
        self.assertEqual(r_conflict.status_code, 409)


if __name__ == "__main__":
    unittest.main()

