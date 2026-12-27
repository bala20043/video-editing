"""Regression tests for Reference-Only Video Analysis intent parsing & agent execution."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_ref_only_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.agent.intent_parser import parse_intent  # noqa: E402
from app.main import app  # noqa: E402


def _make_sample_mp4(dest: Path, color: str = "#204080") -> Path:
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg required")
    subprocess.run(
        [
            ff, "-y",
            "-f", "lavfi", "-i", f"color=c={color}:s=320x180:d=1.5:r=24",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(dest),
        ],
        capture_output=True, check=True, timeout=30,
    )
    return dest


class TestReferenceOnlyAgent(unittest.TestCase):
    client: TestClient
    ref_mp4: Path
    raw_mp4: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.ref_mp4 = _make_sample_mp4(_TEMP_ROOT / "ref_video.mp4", "#101010")
        cls.raw_mp4 = _make_sample_mp4(_TEMP_ROOT / "raw_video.mp4", "#4060A0")
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        _TEMP_DIR.cleanup()

    def _wait_run(self, run_id: str, timeout: float = 40.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            r = self.client.get(f"/api/v1/agent/runs/{run_id}")
            self.assertEqual(r.status_code, 200)
            data = r.json()
            if data["status"] in {"completed", "failed", "cancelled", "awaiting_approval"}:
                return data
            time.sleep(0.15)
        self.fail(f"Agent run {run_id} did not finish within {timeout}s")

    def _upload(self, pid: str, path: Path, role: str) -> str:
        with path.open("rb") as fh:
            r = self.client.post(
                f"/api/v1/projects/{pid}/media",
                data={"role": role},
                files={"file": (path.name, fh, "video/mp4")},
            )
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["id"]

    def test_01_intent_classification_matrix(self) -> None:
        cases = [
            ("Analyze the uploaded reference video.", "analyse_reference"),
            ("Analyse this reference video and explain its editing style.", "analyse_reference"),
            ("Study the reference and give me a summary.", "analyse_reference"),
            (
                "Analyze the uploaded reference video and understand its editing style, scenes, "
                "transitions, camera movements, effects, text animations, colors, and audio. "
                "Give me a clear summary of how this video is edited.",
                "analyse_reference",
            ),
            ("Inspect the reference video.", "analyse_reference"),
            ("Tell me how this reference video is edited.", "analyse_reference"),
            ("Analyze raw footage.", "analyse_raw_footage"),
            ("Inspect uploaded raw videos.", "analyse_raw_footage"),
            ("Tell me what is inside my footage.", "analyse_raw_footage"),
            ("Analyse the raw clips.", "analyse_raw_footage"),
            ("Match my footage to the reference.", "create_edit_plan"),
            ("Create an editing plan using the reference.", "create_edit_plan"),
            ("Analyze the reference and create an editing plan.", "create_edit_plan"),
            ("Edit my videos like the reference.", "create_edit_plan"),
        ]
        for text, expected in cases:
            with self.subTest(instruction=text):
                parsed = parse_intent(text)
                self.assertEqual(parsed.intent, expected, f"Got {parsed.intent} for: {text}")

    def test_02_reference_only_execution_never_touches_raw_or_plan(self) -> None:
        pid = self.client.post("/api/v1/projects", json={"name": "Ref Only E2E"}).json()["id"]
        self._upload(pid, self.ref_mp4, "reference")
        raw_id = self._upload(pid, self.raw_mp4, "raw")

        # Create an existing raw footage profile to confirm it is NOT loaded either
        rf = self.client.post("/api/v1/footage/analyse", json={"project_id": pid, "asset_ids": [raw_id]})
        self.assertEqual(rf.status_code, 202)
        fj_id = rf.json()["id"]
        for _ in range(80):
            jr = self.client.get(f"/api/v1/jobs/{fj_id}").json()
            if jr["status"] in {"completed", "failed"}:
                break
            time.sleep(0.15)
        self.assertEqual(jr["status"], "completed")

        tl_before = self.client.get(f"/api/v1/timeline/{pid}").json()

        r_chat = self.client.post(
            "/api/v1/agent/chat",
            json={
                "project_id": pid,
                "instruction": "Analyze the uploaded reference video and explain its editing style.",
            },
        )
        self.assertEqual(r_chat.status_code, 202)
        final = self._wait_run(r_chat.json()["id"])
        self.assertEqual(final["status"], "completed", final.get("error_message"))

        tools = [t["tool_name"] for t in final["tool_executions"]]
        self.assertIn("analyse_reference_video", tools)
        self.assertNotIn("analyse_raw_footage", tools)
        self.assertNotIn("get_footage_profile", tools)
        self.assertNotIn("generate_editing_plan", tools)
        self.assertNotIn("explain_editing_decisions", tools)

        # Timeline unchanged
        tl_after = self.client.get(f"/api/v1/timeline/{pid}").json()
        self.assertEqual(tl_after["version"], tl_before["version"])
        self.assertEqual(len(tl_after["clips"]), 0)

        # Full structured report returned in result_summary
        summary = final["result_summary"] or ""
        for section in (
            "Reference Video Style Analysis Report",
            "A. Video Information",
            "B. Editing Pace",
            "C. Visual Style",
            "D. Transitions",
            "E. Motion",
            "F. Text & Captions",
            "OCR unavailable",
            "G. Audio",
            "H. Editing-Style Summary",
        ):
            self.assertIn(section, summary)

        # Second call reuses the matching saved reference profile
        r_chat2 = self.client.post(
            "/api/v1/agent/chat",
            json={"project_id": pid, "instruction": "Study the reference and give me a summary."},
        )
        final2 = self._wait_run(r_chat2.json()["id"])
        self.assertEqual(final2["status"], "completed")
        tools2 = [t["tool_name"] for t in final2["tool_executions"]]
        self.assertIn("get_reference_profile", tools2)
        self.assertNotIn("analyse_raw_footage", tools2)
        self.assertNotIn("generate_editing_plan", tools2)
        self.assertIn("Reference Video Style Analysis Report", final2["result_summary"] or "")

    def test_03_no_reference_video_message(self) -> None:
        pid = self.client.post("/api/v1/projects", json={"name": "No Ref Proj"}).json()["id"]
        self._upload(pid, self.raw_mp4, "raw")
        r_chat = self.client.post(
            "/api/v1/agent/chat",
            json={"project_id": pid, "instruction": "Analyze the uploaded reference video."},
        )
        final = self._wait_run(r_chat.json()["id"])
        self.assertEqual(final["status"], "completed")
        tools = [t["tool_name"] for t in final["tool_executions"]]
        self.assertNotIn("analyse_raw_footage", tools)
        self.assertNotIn("generate_editing_plan", tools)
        self.assertIn("No reference video is uploaded", final["result_summary"] or "")

    def test_04_raw_only_and_reference_matching_still_work(self) -> None:
        pid = self.client.post("/api/v1/projects", json={"name": "Match E2E"}).json()["id"]
        self._upload(pid, self.ref_mp4, "reference")
        self._upload(pid, self.raw_mp4, "raw")

        r_raw = self.client.post(
            "/api/v1/agent/chat",
            json={"project_id": pid, "instruction": "Analyze raw footage."},
        )
        f_raw = self._wait_run(r_raw.json()["id"])
        self.assertEqual(f_raw["status"], "completed")
        raw_tools = [t["tool_name"] for t in f_raw["tool_executions"]]
        self.assertIn("analyse_raw_footage", raw_tools)
        self.assertNotIn("generate_editing_plan", raw_tools)

        r_match = self.client.post(
            "/api/v1/agent/chat",
            json={"project_id": pid, "instruction": "Match my footage to the reference."},
        )
        f_match = self._wait_run(r_match.json()["id"])
        self.assertEqual(f_match["status"], "completed")
        match_tools = [t["tool_name"] for t in f_match["tool_executions"]]
        self.assertIn("generate_editing_plan", match_tools)
        self.assertIn("explain_editing_decisions", match_tools)


if __name__ == "__main__":
    unittest.main()

