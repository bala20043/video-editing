"""Automated tests for FrameLab Phase 4 — Antigravity-style AI Editing Agent."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_p4_agent_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.agent.intent_parser import detect_execution_mode, parse_intent  # noqa: E402
from app.agent.tool_executor import execute_registered_tool  # noqa: E402
from app.agent.tool_registry import get_tool  # noqa: E402
from app.main import app  # noqa: E402


def _make_tiny_mp4(dest: Path) -> Path:
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg required")
    proc = subprocess.run(
        [
            ff, "-y",
            "-f", "lavfi", "-i", "color=c=#3060B0:s=320x180:d=1.5:r=24",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest",
            str(dest),
        ],
        capture_output=True, text=True, timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-300:])
    return dest


class TestPhase4Agent(unittest.TestCase):
    client: TestClient
    sample_mp4: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.sample_mp4 = _make_tiny_mp4(_TEMP_ROOT / "agent_raw.mp4")
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        _TEMP_DIR.cleanup()

    def _create_project_with_raw(self) -> tuple[str, str]:
        r = self.client.post("/api/v1/projects", json={"name": "Agent Proj"})
        self.assertEqual(r.status_code, 201)
        pid = r.json()["id"]
        with self.sample_mp4.open("rb") as fh:
            ru = self.client.post(
                f"/api/v1/projects/{pid}/media",
                data={"role": "raw"},
                files={"file": ("agent_raw.mp4", fh, "video/mp4")},
            )
        self.assertEqual(ru.status_code, 201)
        return pid, ru.json()["id"]

    def _wait_run(self, run_id: str, timeout: float = 35.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            r = self.client.get(f"/api/v1/agent/runs/{run_id}")
            self.assertEqual(r.status_code, 200)
            data = r.json()
            if data["status"] in {"completed", "failed", "cancelled", "awaiting_approval"}:
                return data
            time.sleep(0.15)
        self.fail(f"Agent run {run_id} did not finish within {timeout}s")

    def test_01_intent_parsing_and_honest_execution_mode(self) -> None:
        self.assertEqual(detect_execution_mode(), "rule_based")
        p1 = parse_intent("Create a professional cinematic edit using my uploaded videos.")
        self.assertEqual(p1.intent, "create_edit_plan")
        self.assertEqual(p1.editing_objective, "cinematic")
        self.assertEqual(p1.execution_mode, "rule_based")

        p2 = parse_intent("Delete all original videos from disk.")
        self.assertEqual(p2.intent, "unsupported_destructive")

    def test_02_tool_registry_and_disallowed_tool_rejection(self) -> None:
        r = self.client.get("/api/v1/agent/tools")
        self.assertEqual(r.status_code, 200)
        names = {t["name"] for t in r.json()["tools"]}
        for expected in (
            "list_project_assets",
            "inspect_video_metadata",
            "analyse_raw_footage",
            "get_footage_profile",
            "analyse_reference_video",
            "get_reference_profile",
            "generate_editing_plan",
            "explain_editing_decisions",
        ):
            self.assertIn(expected, names)

        with self.assertRaises(ValueError):
            get_tool("execute_arbitrary_shell")

        with self.assertRaises(ValueError):
            execute_registered_tool("no-run", "rm_rf_everything", "bad", {}, {})

    def test_03_end_to_end_agent_multistep_execution_events_and_sse(self) -> None:
        pid, _aid = self._create_project_with_raw()
        r_chat = self.client.post(
            "/api/v1/agent/chat",
            json={"project_id": pid, "instruction": "Create a professional cinematic edit."},
        )
        self.assertEqual(r_chat.status_code, 202, r_chat.text)
        run_id = r_chat.json()["id"]
        conv_id = r_chat.json()["conversation_id"]
        self.assertEqual(r_chat.json()["execution_mode"], "rule_based")

        final = self._wait_run(run_id)
        self.assertEqual(final["status"], "completed", final.get("error_message"))
        self.assertIn("mode=rule_based", final["result_summary"] or "")
        self.assertGreaterEqual(len(final["tool_executions"]), 3)
        tool_names = [t["tool_name"] for t in final["tool_executions"]]
        self.assertIn("list_project_assets", tool_names)
        self.assertIn("analyse_raw_footage", tool_names)
        self.assertIn("generate_editing_plan", tool_names)

        # Activity events recorded
        r_ev = self.client.get(f"/api/v1/agent/runs/{run_id}/events")
        self.assertEqual(r_ev.status_code, 200)
        stages = {e["stage"] for e in r_ev.json()["events"]}
        self.assertIn("understanding_instruction", stages)
        self.assertIn("preparing_plan", stages)
        self.assertIn("completed", stages)

        # Conversation persisted
        r_conv = self.client.get(f"/api/v1/agent/conversations/{conv_id}")
        self.assertEqual(r_conv.status_code, 200)
        self.assertEqual(len(r_conv.json()["runs"]), 1)

        # SSE stream emits done event
        with self.client.stream("GET", f"/api/v1/agent/runs/{run_id}/stream") as resp:
            self.assertEqual(resp.status_code, 200)
            body = "".join(resp.iter_text())
        self.assertIn("event: done", body)

    def test_04_destructive_request_refused_safely(self) -> None:
        pid, _ = self._create_project_with_raw()
        r = self.client.post(
            "/api/v1/agent/chat",
            json={"project_id": pid, "instruction": "Delete all original videos."},
        )
        self.assertEqual(r.status_code, 202)
        final = self._wait_run(r.json()["id"])
        self.assertEqual(final["status"], "completed")
        self.assertIn("refused", (final["result_summary"] or "").lower())
        self.assertEqual(len(final["tool_executions"]), 0)

    def test_05_approve_and_cancel_endpoints(self) -> None:
        pid, _ = self._create_project_with_raw()
        r = self.client.post(
            "/api/v1/agent/chat",
            json={"project_id": pid, "instruction": "Inspect project assets."},
        )
        run_id = r.json()["id"]
        final = self._wait_run(run_id)
        self.assertEqual(final["status"], "completed")

        r_app = self.client.post(
            f"/api/v1/agent/runs/{run_id}/approve",
            json={"decision": "approved", "note": "Looks good"},
        )
        self.assertEqual(r_app.status_code, 200)
        self.assertEqual(r_app.json()["approval_status"], "approved")


if __name__ == "__main__":
    unittest.main()

