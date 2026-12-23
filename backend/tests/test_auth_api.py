"""Automated tests for FrameLab Phase G: Auth API, Public Config & Dual-Mode Isolation."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import _resolve_cors_origins, app
from app.services import editable_projects as ep
from app.services import supabase_client as sc

CLOUD_CFG = sc.SupabaseConfig(
    url="https://rctwmscyomglapfwdfal.supabase.co",
    publishable_key="sb_publishable_test_only",
    secret_key="sb_secret_never_leak_this",
)
LOCAL_CFG = sc.SupabaseConfig(url="", publishable_key="", secret_key="")

USER_A = "11111111-1111-4111-8111-111111111111"
USER_B = "22222222-2222-4222-8222-222222222222"


class _FakeAuth:
    def __init__(self) -> None:
        self.signed_out = False

    def sign_up(self, payload: dict) -> SimpleNamespace:
        return SimpleNamespace(
            user=SimpleNamespace(
                id=USER_A,
                email=payload["email"],
                user_metadata={"display_name": payload["options"]["data"]["display_name"]},
            ),
            session=None,
        )

    def sign_in_with_password(self, payload: dict) -> SimpleNamespace:
        if payload["password"] != "CorrectHorse1!":
            raise RuntimeError("Invalid credentials")
        return SimpleNamespace(
            user=SimpleNamespace(id=USER_A, email=payload["email"], user_metadata={"display_name": "Bala"}),
            session=SimpleNamespace(access_token="valid-jwt-a", refresh_token="ref-a", expires_at=9999999999, token_type="bearer"),
        )

    def get_user(self, token: str) -> SimpleNamespace:
        if token == "valid-jwt-a":
            return SimpleNamespace(user=SimpleNamespace(id=USER_A, email="a@example.com"))
        if token == "valid-jwt-b":
            return SimpleNamespace(user=SimpleNamespace(id=USER_B, email="b@example.com"))
        if token == "expired-jwt":
            raise PermissionError("Invalid or expired authentication token.")
        raise PermissionError("Invalid or expired authentication token.")

    def sign_out(self) -> None:
        self.signed_out = True


class _FakeCloudClient:
    def __init__(self) -> None:
        self.auth = _FakeAuth()
        self.postgrest = SimpleNamespace(auth=lambda _token: None)


class AuthAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="framelab-p9g-test-"))
        self.orig_root = ep.LOCAL_EDITABLE_ROOT
        ep.LOCAL_EDITABLE_ROOT = self.tmp / "editable_projects"
        self.client = TestClient(app)

    def tearDown(self) -> None:
        ep.LOCAL_EDITABLE_ROOT = self.orig_root
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_public_config_never_exposes_secrets_in_cloud_or_local(self) -> None:
        with patch.object(sc, "load_supabase_config", return_value=CLOUD_CFG):
            r = self.client.get("/api/config/public")
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertEqual(body["mode"], "cloud")
            self.assertTrue(body["supabase_enabled"])
            self.assertTrue(body["cloud_rendering_worker_required"])
            self.assertNotIn("sb_secret_never_leak_this", r.text)
            self.assertNotIn("secret_key", body)

        with patch.object(sc, "load_supabase_config", return_value=LOCAL_CFG):
            r2 = self.client.get("/api/config/public")
            self.assertEqual(r2.status_code, 200)
            body2 = r2.json()
            self.assertEqual(body2["mode"], "local")
            self.assertFalse(body2["supabase_enabled"])
            self.assertIsNone(body2["supabase_url"])

    def test_auth_me_missing_invalid_expired_and_valid_tokens(self) -> None:
        fake = _FakeCloudClient()
        with patch.object(sc, "load_supabase_config", return_value=CLOUD_CFG), \
             patch.object(sc, "get_publishable_client", return_value=fake):
            # Missing token
            self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
            # Malformed header
            self.assertEqual(self.client.get("/api/auth/me", headers={"Authorization": "Basic abc"}).status_code, 401)
            # Invalid token
            self.assertEqual(self.client.get("/api/auth/me", headers={"Authorization": "Bearer bogus"}).status_code, 401)
            # Expired token
            self.assertEqual(self.client.get("/api/auth/me", headers={"Authorization": "Bearer expired-jwt"}).status_code, 401)
            # Valid token
            ok = self.client.get("/api/auth/me", headers={"Authorization": "Bearer valid-jwt-a"})
            self.assertEqual(ok.status_code, 200)
            self.assertTrue(ok.json()["authenticated"])
            self.assertEqual(ok.json()["user"]["id"], USER_A)

    def test_auth_local_mode_explicit_and_rejects_cloud_endpoints(self) -> None:
        with patch.object(sc, "load_supabase_config", return_value=LOCAL_CFG):
            me = self.client.get("/api/auth/me")
            self.assertEqual(me.status_code, 200)
            self.assertEqual(me.json(), {"mode": "local", "authenticated": False, "user": None})

            su = self.client.post("/api/auth/signup", json={"email": "a@example.com", "password": "Password1!"})
            self.assertEqual(su.status_code, 503)

            li = self.client.post("/api/auth/login", json={"email": "a@example.com", "password": "Password1!"})
            self.assertEqual(li.status_code, 503)

            lo = self.client.post("/api/auth/logout")
            self.assertEqual(lo.status_code, 200)
            self.assertEqual(lo.json()["mode"], "local")

    def test_signup_login_logout_cloud_flow_with_mocks(self) -> None:
        fake = _FakeCloudClient()
        with patch.object(sc, "load_supabase_config", return_value=CLOUD_CFG), \
             patch.object(sc, "get_publishable_client", return_value=fake):
            # Bad email rejected
            bad_email = self.client.post("/api/auth/signup", json={"email": "not-an-email", "password": "Password1!"})
            self.assertEqual(bad_email.status_code, 400)

            # Valid signup (no password echoed)
            su = self.client.post("/api/auth/signup", json={"email": "Bala@Example.com", "password": "Password1!", "display_name": "Bala"})
            self.assertEqual(su.status_code, 201)
            self.assertTrue(su.json()["email_confirmation_required"])
            self.assertNotIn("Password1!", su.text)

            # Wrong password -> 401
            bad_login = self.client.post("/api/auth/login", json={"email": "bala@example.com", "password": "wrong"})
            self.assertEqual(bad_login.status_code, 401)

            # Valid login -> 200 with bearer session
            ok_login = self.client.post("/api/auth/login", json={"email": "bala@example.com", "password": "CorrectHorse1!"})
            self.assertEqual(ok_login.status_code, 200)
            self.assertEqual(ok_login.json()["session"]["access_token"], "valid-jwt-a")

            # Logout with valid token
            lo = self.client.post("/api/auth/logout", headers={"Authorization": "Bearer valid-jwt-a"})
            self.assertEqual(lo.status_code, 200)
            self.assertEqual(lo.json()["status"], "signed_out")
            self.assertTrue(fake.auth.signed_out)

    def test_user_a_cannot_access_user_b_project(self) -> None:
        created = ep.create_project(USER_B, {
            "title": "User B Private",
            "narration": {"language": "en", "voice": "en-US-AriaNeural", "script": "Secret script."},
            "template": {"template_id": "glass", "aspect_ratio": "16:9"},
        })
        pid_b = created["project"]["id"]
        with self.assertRaises(PermissionError):
            ep.open_project(USER_A, pid_b)

    def test_cors_origins_env_override(self) -> None:
        with patch.dict("os.environ", {"FRAMELAB_CORS_ORIGINS": "https://framelab.example.com/, https://app.example.com"}):
            self.assertEqual(_resolve_cors_origins(), ["https://framelab.example.com", "https://app.example.com"])


if __name__ == "__main__":
    unittest.main()

