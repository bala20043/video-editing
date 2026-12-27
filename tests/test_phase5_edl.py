"""Tests for Phase 5 EDL generation from real Phase 4 EditingDecisionPlans."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_p5_edl_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.db.database import utc_now  # noqa: E402
from app.engines.editing_decisions.decision_engine import save_editing_plan  # noqa: E402
from app.engines.editing_decisions.models import EditingDecisionPlan, SelectedShotDecision  # noqa: E402
from app.main import app  # noqa: E402


def _make_mp4(dest: Path, dur: float = 4.0) -> Path:
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg required")
    p = subprocess.run(
        [
            ff, "-y",
            "-f", "lavfi", "-i", f"color=c=#3366AA:s=320x180:d={dur}:r=24",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={dur}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(dest),
        ],
        capture_output=True, text=True, timeout=30,
    )
    if p.returncode != 0:
        raise RuntimeError(p.stderr[-300:])
    return dest


class TestPhase5EDL(unittest.TestCase):
    client: TestClient
    sample_mp4: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.sample_mp4 = _make_mp4(_TEMP_ROOT / "edl_src.mp4", 4.0)
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        _TEMP_DIR.cleanup()

    def _setup_project_and_asset(self) -> tuple[str, str]:
        r = self.client.post("/api/v1/projects", json={"name": "EDL Test"})
        pid = r.json()["id"]
        with self.sample_mp4.open("rb") as fh:
            ru = self.client.post(
                f"/api/v1/projects/{pid}/media",
                data={"role": "raw"},
                files={"file": ("edl_src.mp4", fh, "video/mp4")},
            )
        self.assertEqual(ru.status_code, 201)
        return pid, ru.json()["id"]

    def test_01_generate_timeline_and_edl_from_real_plan(self) -> None:
        pid, aid = self._setup_project_and_asset()
        now = utc_now()
        plan_id = str(uuid.uuid4())
        plan = EditingDecisionPlan(
            plan_id=plan_id,
            project_id=pid,
            title="Cinematic Test Plan",
            source_footage_ids=[aid],
            reference_profile_ids=[],
            user_instruction="Create cinematic edit",
            editing_objective="cinematic",
            selected_shots=[
                SelectedShotDecision(
                    order_index=1, shot_id="s1", asset_id=aid,
                    source_start_sec=0.0, source_end_sec=2.0, suggested_duration_sec=1.5,
                    story_role="opening", score=0.9, reason="Strong opening brightness",
                ),
                SelectedShotDecision(
                    order_index=2, shot_id="s2", asset_id=aid,
                    source_start_sec=2.0, source_end_sec=4.0, suggested_duration_sec=2.0,
                    story_role="ending", score=0.85, reason="Clean closing shot",
                ),
            ],
            created_at=now,
            updated_at=now,
        )
        save_editing_plan(plan)

        r = self.client.post(f"/api/v1/timeline/{pid}/generate-from-plan", json={"plan_id": plan_id})
        self.assertEqual(r.status_code, 200, r.text)
        tl = r.json()
        self.assertEqual(len(tl["edl_entries"]), 2)
        self.assertEqual(len(tl["clips"]), 2)
        # Integer ms precision check
        e0, e1 = tl["edl_entries"][0], tl["edl_entries"][1]
        self.assertEqual(e0["timeline_position_ms"], 0)
        self.assertEqual(e0["source_out_ms"] - e0["source_in_ms"], 1500)
        self.assertEqual(e1["timeline_position_ms"], 1500)
        self.assertEqual(e0["decision_plan_id"], plan_id)
        self.assertEqual(e0["source_media_id"], aid)

    def test_02_reject_plan_referencing_missing_media(self) -> None:
        pid, _ = self._setup_project_and_asset()
        now = utc_now()
        plan_id = str(uuid.uuid4())
        bad_plan = EditingDecisionPlan(
            plan_id=plan_id,
            project_id=pid,
            title="Bad Media Plan",
            source_footage_ids=["missing-asset"],
            user_instruction="test",
            selected_shots=[
                SelectedShotDecision(
                    order_index=1, shot_id="s1", asset_id="00000000-0000-4000-8000-000000000999",
                    source_start_sec=0.0, source_end_sec=1.0, suggested_duration_sec=1.0,
                    score=0.5, reason="missing",
                )
            ],
            created_at=now,
            updated_at=now,
        )
        save_editing_plan(bad_plan)
        r = self.client.post(f"/api/v1/timeline/{pid}/generate-from-plan", json={"plan_id": plan_id})
        self.assertEqual(r.status_code, 400)


if __name__ == "__main__":
    unittest.main()

