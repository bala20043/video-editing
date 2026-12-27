"""Tests for Phase 5 AI Agent timeline tool integration & approval gating."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_p5_agent_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.agent.tool_registry import get_tool  # noqa: E402
from app.db.database import utc_now  # noqa: E402
from app.engines.editing_decisions.decision_engine import save_editing_plan  # noqa: E402
from app.engines.editing_decisions.models import EditingDecisionPlan, SelectedShotDecision  # noqa: E402
from app.main import app  # noqa: E402


def _make_mp4(dest: Path) -> Path:
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg required")
    subprocess.run(
        [
            ff, "-y",
            "-f", "lavfi", "-i", "color=c=#3060A0:s=320x180:d=3.0:r=24",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(dest),
        ],
        capture_output=True, check=True, timeout=30,
    )
    return dest


class TestPhase5AgentIntegration(unittest.TestCase):
    client: TestClient
    sample_mp4: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.sample_mp4 = _make_mp4(_TEMP_ROOT / "p5_agent.mp4")
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        _TEMP_DIR.cleanup()

    def _wait_run(self, run_id: str, timeout: float = 20.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            r = self.client.get(f"/api/v1/agent/runs/{run_id}")
            data = r.json()
            if data["status"] in {"completed", "failed", "cancelled", "awaiting_approval"}:
                return data
            time.sleep(0.1)
        self.fail(f"Run {run_id} timed out")

    def test_01_timeline_tools_registered_with_approval_flags(self) -> None:
        for ro in ("get_timeline", "inspect_timeline"):
            self.assertEqual(get_tool(ro).permission, "read_only")
        for sm in (
            "generate_timeline_from_editing_plan",
            "propose_clip_move",
            "propose_clip_trim",
            "propose_clip_split",
            "propose_track_change",
        ):
            self.assertEqual(get_tool(sm).permission, "state_modifying")

    def test_02_agent_proposes_waits_for_approval_then_applies(self) -> None:
        r = self.client.post("/api/v1/projects", json={"name": "Agent TL Proj"})
        pid = r.json()["id"]
        with self.sample_mp4.open("rb") as fh:
            aid = self.client.post(
                f"/api/v1/projects/{pid}/media",
                data={"role": "raw"},
                files={"file": ("p5_agent.mp4", fh, "video/mp4")},
            ).json()["id"]

        now = utc_now()
        plan_id = str(uuid.uuid4())
        save_editing_plan(
            EditingDecisionPlan(
                plan_id=plan_id,
                project_id=pid,
                title="Plan for Agent",
                source_footage_ids=[aid],
                user_instruction="Cinematic",
                selected_shots=[
                    SelectedShotDecision(
                        order_index=1, shot_id="s1", asset_id=aid,
                        source_start_sec=0.0, source_end_sec=2.5, suggested_duration_sec=2.0,
                        score=0.9, reason="Good clip",
                    )
                ],
                created_at=now,
                updated_at=now,
            )
        )

        # Ask agent to generate timeline from plan -> MUST pause awaiting_approval
        r_chat = self.client.post(
            "/api/v1/agent/chat",
            json={"project_id": pid, "instruction": "Generate timeline from the editing plan."},
        )
        self.assertEqual(r_chat.status_code, 202)
        run_id = r_chat.json()["id"]
        paused = self._wait_run(run_id)
        self.assertEqual(paused["status"], "awaiting_approval")
        self.assertTrue(paused["approval_required"])

        # Timeline must still be EMPTY before approval
        self.assertEqual(len(self.client.get(f"/api/v1/timeline/{pid}").json()["clips"]), 0)

        # Approve -> executes approved tool and populates timeline
        r_app = self.client.post(
            f"/api/v1/agent/runs/{run_id}/approve",
            json={"decision": "approved", "note": "Apply it"},
        )
        self.assertEqual(r_app.status_code, 200)
        self.assertEqual(r_app.json()["status"], "completed")
        self.assertEqual(len(self.client.get(f"/api/v1/timeline/{pid}").json()["clips"]), 1)

    def test_03_agent_rejection_leaves_timeline_unchanged(self) -> None:
        r = self.client.post("/api/v1/projects", json={"name": "Agent Reject Proj"})
        pid = r.json()["id"]
        with self.sample_mp4.open("rb") as fh:
            aid = self.client.post(
                f"/api/v1/projects/{pid}/media",
                data={"role": "raw"},
                files={"file": ("p5_agent.mp4", fh, "video/mp4")},
            ).json()["id"]

        now = utc_now()
        save_editing_plan(
            EditingDecisionPlan(
                plan_id=str(uuid.uuid4()),
                project_id=pid,
                title="Rejectable Plan",
                source_footage_ids=[aid],
                user_instruction="Fast",
                selected_shots=[
                    SelectedShotDecision(
                        order_index=1, shot_id="s1", asset_id=aid,
                        source_start_sec=0.0, source_end_sec=2.0, suggested_duration_sec=1.5,
                        score=0.8, reason="clip",
                    )
                ],
                created_at=now,
                updated_at=now,
            )
        )
        run_id = self.client.post(
            "/api/v1/agent/chat",
            json={"project_id": pid, "instruction": "Build timeline from editing plan."},
        ).json()["id"]
        self.assertEqual(self._wait_run(run_id)["status"], "awaiting_approval")

        r_rej = self.client.post(
            f"/api/v1/agent/runs/{run_id}/approve",
            json={"decision": "rejected"},
        )
        self.assertEqual(r_rej.status_code, 200)
        self.assertEqual(r_rej.json()["status"], "cancelled")
        self.assertEqual(len(self.client.get(f"/api/v1/timeline/{pid}").json()["clips"]), 0)


if __name__ == "__main__":
    unittest.main()

