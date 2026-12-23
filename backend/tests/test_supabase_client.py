"""Unit tests for FrameLab Phase 9 (Phases B-D) Supabase client and migration guardrails."""

from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace

from app.services import supabase_client as sc

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATION_FILE = REPO_ROOT / "supabase" / "migrations" / "20261223000100_phase9_schema_and_storage.sql"

UID_A = "11111111-1111-4111-8111-111111111111"
UID_B = "22222222-2222-4222-8222-222222222222"
PID_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
AID_A = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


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


class _FakeStorageBucket:
    def __init__(self) -> None:
        self.last_call: tuple[str, int] | None = None

    def create_signed_url(self, path: str, expires_in: int) -> dict:
        self.last_call = (path, expires_in)
        return {"signedURL": f"https://example.supabase.co/signed/{path}?ttl={expires_in}"}


class _FakeClient:
    def __init__(self, projects: list[dict]) -> None:
        self._projects = projects
        self.bucket = _FakeStorageBucket()
        self.storage = SimpleNamespace(from_=lambda _name: self.bucket)

    def table(self, name: str) -> _FakeQuery:
        assert name == "projects"
        return _FakeQuery(self._projects)


class SupabaseClientTests(unittest.TestCase):
    def test_local_mode_fallback_when_env_missing(self) -> None:
        cfg = sc.load_supabase_config({})
        self.assertFalse(cfg.is_configured)
        self.assertFalse(cfg.has_secret_key)
        self.assertEqual(cfg.mode, "local")
        self.assertIsNone(sc.get_publishable_client(cfg))
        self.assertIsNone(sc.get_admin_client(cfg))

    def test_public_config_never_exposes_secret_key(self) -> None:
        cfg = sc.load_supabase_config({
            "SUPABASE_URL": "https://rctwmscyomglapfwdfal.supabase.co/",
            "SUPABASE_PUBLISHABLE_KEY": "sb_publishable_demo",
            "SUPABASE_SECRET_KEY": "sb_secret_super_sensitive",
        })
        pub = cfg.public_dict()
        self.assertEqual(pub["mode"], "cloud")
        self.assertTrue(pub["supabase_enabled"])
        self.assertEqual(pub["supabase_url"], "https://rctwmscyomglapfwdfal.supabase.co")
        self.assertNotIn("supabase_secret_key", pub)
        self.assertNotIn("sb_secret_super_sensitive", str(pub))
        self.assertEqual(tuple(pub["buckets"]), sc.PRIVATE_BUCKETS)

    def test_build_user_storage_path_and_traversal_rejection(self) -> None:
        path = sc.build_user_storage_path(UID_A, PID_A, AID_A, "../../evil video (1).mp4")
        self.assertEqual(path, f"{UID_A}/{PID_A}/{AID_A}/evil_video_1_.mp4")
        with self.assertRaises(ValueError):
            sc.build_user_storage_path("not-a-uuid", PID_A, AID_A, "a.mp4")
        with self.assertRaises(ValueError):
            sc.build_user_storage_path(UID_A, "../other", AID_A, "a.mp4")

    def test_validate_upload_bucket_mime_and_size(self) -> None:
        sc.validate_upload("reference-files", "video/mp4", 1024)
        with self.assertRaises(ValueError):
            sc.validate_upload("public-bucket", "video/mp4", 1024)
        with self.assertRaises(ValueError):
            sc.validate_upload("generated-videos", "application/x-msdownload", 1024)
        with self.assertRaises(ValueError):
            sc.validate_upload("source-media", "video/mp4", 0)
        with self.assertRaises(ValueError):
            sc.validate_upload("source-media", "video/mp4", sc.MAX_BUCKET_FILE_BYTES + 1)

    def test_ownership_enforcement_and_signed_url_isolation(self) -> None:
        client = _FakeClient([{"id": PID_A, "user_id": UID_A, "title": "My Video", "status": "draft"}])
        # Owner succeeds
        row = sc.assert_project_ownership(client, PID_A, UID_A)
        self.assertEqual(row["id"], PID_A)
        path = sc.build_user_storage_path(UID_A, PID_A, AID_A, "clip.mp4")
        url = sc.create_signed_media_url(client, "source-media", path, UID_A, expires_in=300)
        self.assertIn("ttl=300", url)

        # Another user is denied for both DB project and storage object
        with self.assertRaises(PermissionError):
            sc.assert_project_ownership(client, PID_A, UID_B)
        with self.assertRaises(PermissionError):
            sc.create_signed_media_url(client, "source-media", path, UID_B)
        with self.assertRaises(PermissionError):
            sc.create_signed_media_url(client, "source-media", f"{UID_A}/{PID_A}/../../escape.mp4", UID_A)

    def test_migration_defines_all_tables_rls_and_private_buckets(self) -> None:
        sql = MIGRATION_FILE.read_text(encoding="utf-8")
        for tbl in ("profiles", "projects", "project_assets", "generation_jobs", "project_versions"):
            self.assertIn(f"create table if not exists public.{tbl}", sql)
            self.assertIn(f"alter table public.{tbl} enable row level security", sql)
        for bucket in sc.PRIVATE_BUCKETS:
            self.assertIn(f"'{bucket}'", sql)
        self.assertNotIn("auth.role()", sql)
        self.assertNotIn("public = true", sql.lower())
        self.assertIn("private.owns_storage_object(name)", sql)


if __name__ == "__main__":
    unittest.main()

