"""Automated tests for FrameLab Phase E: Editable AI Video Projects & Versioning."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.services import editable_projects as ep
from app.services import supabase_client as sc
from app.services import video_creation as vc

USER_A = "11111111-1111-4111-8111-111111111111"
USER_B = "22222222-2222-4222-8222-222222222222"


def _sample_payload(title: str = "How GPS Works", script: str = "Satellites broadcast precise time signals.") -> dict:
    return {
        "title": title,
        "description": "Editable educational film",
        "project_type": "ai_video",
        "storyboard": {"duration": 30, "acts": [{"id": "main", "title": "Intro"}], "shots": [{"id": "s01", "start": 0, "end": 30}]},
        "narration": {"language": "en", "voice": "en-US-AriaNeural", "script": script},
        "template": {"template_id": "cosmos", "aspect_ratio": "16:9", "include_text_overlays": True},
        "media_asset_ids": ["asset-img-1"],
        "reference_asset_ids": ["ref-vid-1"],
        "audio": {"include_music": True, "music_volume_db": -16.0},
        "captions": {"enabled": True, "language": "en", "style": {"font_size": 34}},
        "render_settings": {"target_duration_sec": 30, "fps": 30},
    }


class _FakeStorageBucket:
    def __init__(self, store: dict[str, bytes]) -> None:
        self._store = store

    def upload(self, path: str, data: bytes, file_options: dict | None = None) -> dict:
        self._store[path] = bytes(data)
        return {"path": path}

    def download(self, path: str) -> bytes:
        return self._store[path]


class _FakeTableQuery:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows
        self._op = "select"
        self._filters: list[tuple[str, object]] = []
        self._payload = None
        self._order_col = None
        self._order_desc = False
        self._limit_n = None

    def select(self, *_args) -> _FakeTableQuery:
        self._op = "select"
        return self

    def insert(self, payload: dict) -> _FakeTableQuery:
        self._op = "insert"
        self._payload = dict(payload)
        return self

    def update(self, payload: dict) -> _FakeTableQuery:
        self._op = "update"
        self._payload = dict(payload)
        return self

    def eq(self, col: str, val: object) -> _FakeTableQuery:
        self._filters.append((col, val))
        return self

    def order(self, col: str, desc: bool = False) -> _FakeTableQuery:
        self._order_col = col
        self._order_desc = desc
        return self

    def limit(self, n: int) -> _FakeTableQuery:
        self._limit_n = n
        return self

    def execute(self) -> SimpleNamespace:
        if self._op == "insert":
            self._rows.append(self._payload)
            return SimpleNamespace(data=[self._payload])
        matched = [r for r in self._rows if all(str(r.get(c)) == str(v) for c, v in self._filters)]
        if self._op == "update":
            for r in matched:
                r.update(self._payload)
            return SimpleNamespace(data=matched)
        if self._order_col:
            matched.sort(key=lambda r: r.get(self._order_col, ""), reverse=self._order_desc)
        if self._limit_n is not None:
            matched = matched[: self._limit_n]
        return SimpleNamespace(data=matched)


class _FakeCloudClient:
    def __init__(self) -> None:
        self.tables: dict[str, list[dict]] = {
            "projects": [],
            "project_versions": [],
            "generation_jobs": [],
        }
        self.objects: dict[str, bytes] = {}
        self.storage = SimpleNamespace(from_=lambda _bucket: _FakeStorageBucket(self.objects))

    def table(self, name: str) -> _FakeTableQuery:
        return _FakeTableQuery(self.tables[name])


class EditableProjectsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="framelab-p9e-test-"))
        self.orig_editable = ep.LOCAL_EDITABLE_ROOT
        self.orig_generated = vc.GENERATED_ROOT
        ep.LOCAL_EDITABLE_ROOT = self.tmp / "editable_projects"
        vc.GENERATED_ROOT = self.tmp / "generated"
        self.client = TestClient(app)

    def tearDown(self) -> None:
        ep.LOCAL_EDITABLE_ROOT = self.orig_editable
        vc.GENERATED_ROOT = self.orig_generated
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_save_open_list_version_and_non_destructive_restore(self) -> None:
        created = ep.create_project(USER_A, _sample_payload("GPS v1", "First script."))
        pid = created["project"]["id"]
        self.assertEqual(created["manifest"]["version_number"], 1)
        self.assertEqual(created["manifest"]["media_asset_ids"], ["asset-img-1"])
        self.assertEqual(created["manifest"]["reference_asset_ids"], ["ref-vid-1"])

        v2_payload = _sample_payload("GPS v2", "Second updated script.")
        v2 = ep.create_version(USER_A, pid, v2_payload, description="Narration tweak")
        self.assertEqual(v2["version"]["version_number"], 2)

        # Restore v1 -> must create v3 without deleting v1 or v2!
        restored = ep.restore_version(USER_A, pid, 1)
        self.assertEqual(restored["version"]["version_number"], 3)
        self.assertEqual(restored["manifest"]["title"], "GPS v1")
        self.assertEqual(restored["manifest"]["narration"]["script"], "First script.")

        versions = ep.list_versions(USER_A, pid)
        self.assertEqual([v["version_number"] for v in versions], [3, 2, 1])

        reopened = ep.open_project(USER_A, pid)
        self.assertEqual(reopened["manifest"]["title"], "GPS v1")
        self.assertEqual(len(ep.list_projects(USER_A)), 1)

    def test_duplicate_project_and_ownership_isolation(self) -> None:
        created = ep.create_project(USER_A, _sample_payload("Original Film"))
        pid = created["project"]["id"]

        dup = ep.duplicate_project(USER_A, pid, new_title="Remixed Film")
        self.assertNotEqual(dup["project"]["id"], pid)
        self.assertEqual(dup["manifest"]["title"], "Remixed Film")
        self.assertEqual(dup["manifest"]["version_number"], 1)
        self.assertEqual(dup["manifest"]["media_asset_ids"], ["asset-img-1"])

        # User B must not access, mutate, restore, or duplicate User A's project
        self.assertEqual(ep.list_projects(USER_B), [])
        with self.assertRaises(PermissionError):
            ep.open_project(USER_B, pid)
        with self.assertRaises(PermissionError):
            ep.create_version(USER_B, pid, _sample_payload("Hacked"))
        with self.assertRaises(PermissionError):
            ep.restore_version(USER_B, pid, 1)
        with self.assertRaises(PermissionError):
            ep.duplicate_project(USER_B, pid)

    def test_rejects_unsafe_manifest_fields_and_arbitrary_code(self) -> None:
        bad_secret = _sample_payload()
        bad_secret["supabase_secret_key"] = "sb_secret_nope"
        with self.assertRaises(ValueError):
            ep.create_project(USER_A, bad_secret)

        bad_html = _sample_payload()
        bad_html["python_code"] = "import os"
        with self.assertRaises(ValueError):
            ep.create_project(USER_A, bad_html)

        bad_script_tag = _sample_payload(title="Bad <script>alert(1)</script>")
        with self.assertRaises(ValueError):
            ep.create_project(USER_A, bad_script_tag)

        bad_tpl = _sample_payload()
        bad_tpl["template"]["template_id"] = "unvalidated_custom_tpl"
        with self.assertRaises(ValueError):
            ep.create_project(USER_A, bad_tpl)

    def test_safe_rerender_survives_temp_cleanup(self) -> None:
        created = ep.create_project(USER_A, _sample_payload("GPS Tamil", "வணக்கம் பிரேம்லேப்."))
        pid = created["project"]["id"]

        # Simulate temporary rendering output deletion
        temp_dir = self.tmp / "generated" / "old-job" / "out"
        temp_dir.mkdir(parents=True, exist_ok=True)
        (temp_dir / "picture.mp4").write_bytes(b"temp")
        shutil.rmtree(temp_dir, ignore_errors=True)

        fake_job = {"job_id": "20261223-120000-abcdef", "status": "queued"}
        with patch.object(vc, "create_job", return_value=fake_job) as mocked:
            res = ep.rerender_project(USER_A, pid, enqueue=False)
            mocked.assert_called_once()
            kwargs = mocked.call_args.kwargs
            self.assertEqual(kwargs["topic"], "GPS Tamil")
            self.assertEqual(kwargs["template"], "cosmos")
            self.assertEqual(res["job"]["job_id"], "20261223-120000-abcdef")

    def test_cloud_mode_storage_paths_and_api_auth_required(self) -> None:
        fake_cloud = _FakeCloudClient()
        created = ep.create_project(USER_A, _sample_payload("Cloud Film"), cloud_client=fake_cloud)
        pid = created["project"]["id"]
        path = created["version"]["manifest_storage_path"]
        self.assertTrue(path.startswith(f"{USER_A}/{pid}/"))
        self.assertIn(path, fake_cloud.objects)
        stored = json.loads(fake_cloud.objects[path].decode("utf-8"))
        self.assertEqual(stored["title"], "Cloud Film")

        # Cloud API must reject unauthenticated requests with 401
        fake_cfg = sc.SupabaseConfig(url="https://demo.supabase.co", publishable_key="sb_pub", secret_key="")
        with patch.object(sc, "load_supabase_config", return_value=fake_cfg):
            r = self.client.get("/api/editable-projects")
            self.assertEqual(r.status_code, 401)

    def test_api_local_mode_roundtrip(self) -> None:
        fake_local = sc.SupabaseConfig(url="", publishable_key="", secret_key="")
        with patch.object(sc, "load_supabase_config", return_value=fake_local):
            create_r = self.client.post("/api/editable-projects", json=_sample_payload("Desktop Local"))
            self.assertEqual(create_r.status_code, 201)
            pid = create_r.json()["project"]["id"]

            upd_r = self.client.put(f"/api/editable-projects/{pid}", json=_sample_payload("Desktop Local v2", "Edited."))
            self.assertEqual(upd_r.status_code, 200)
            self.assertEqual(upd_r.json()["version"]["version_number"], 2)

            ver_r = self.client.get(f"/api/editable-projects/{pid}/versions")
            self.assertEqual(ver_r.status_code, 200)
            self.assertEqual(len(ver_r.json()["versions"]), 2)

            res_r = self.client.post(f"/api/editable-projects/{pid}/versions/1/restore")
            self.assertEqual(res_r.status_code, 201)
            self.assertEqual(res_r.json()["version"]["version_number"], 3)

            dup_r = self.client.post(f"/api/editable-projects/{pid}/duplicate", json={"title": "Copy"})
            self.assertEqual(dup_r.status_code, 201)
            self.assertEqual(dup_r.json()["manifest"]["title"], "Copy")

    def test_create_manifest_from_existing_job(self) -> None:
        jid = "20261223-110000-abc123"
        jdir = vc.GENERATED_ROOT / jid
        jdir.mkdir(parents=True, exist_ok=True)
        (jdir / "job.json").write_text(json.dumps({
            "job_id": jid,
            "status": "completed",
            "params": {
                "topic": "Captured GPS",
                "script": "Captured narration.",
                "aspect_ratio": "16:9",
                "language": "en",
                "voice": "en-US-AriaNeural",
                "template": "glass",
                "include_music": True,
                "include_text_overlays": True,
                "target_duration_sec": 30,
                "media_files": [{"filename": "media-1.png", "original_name": "earth.png"}],
            },
            "output": {"duration": 30.0},
        }), encoding="utf-8")
        (jdir / "storyboard.json").write_text(json.dumps({"duration": 30, "acts": [], "shots": []}), encoding="utf-8")

        created = ep.create_manifest_from_job(USER_A, jid)
        self.assertEqual(created["manifest"]["source_job_id"], jid)
        self.assertEqual(created["manifest"]["media_asset_ids"], ["earth.png"])
        self.assertEqual(created["manifest"]["narration"]["script"], "Captured narration.")


if __name__ == "__main__":
    unittest.main()

