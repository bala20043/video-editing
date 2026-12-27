"""Automated tests for FrameLab Phase 4 — AI Editing Decision Engine."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_p4_decisions_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.db.database import utc_now  # noqa: E402
from app.engines.editing_decisions.decision_engine import generate_editing_plan  # noqa: E402
from app.engines.footage_intel.footage_analyzer import save_footage_profile  # noqa: E402
from app.engines.footage_intel.models import (  # noqa: E402
    DuplicateMatch,
    FootageAnalysisProfile,
    FootageAudioAnalysis,
    RawVideoMetadata,
    ShotInfo,
    TimeInterval,
)
from app.engines.reference_intel.models import (  # noqa: E402
    AudioProfile,
    ColorProfile,
    EditingPace,
    PaletteColor,
    ReferenceStyleProfile,
    SceneStatistics,
    TransitionProfile,
)
from app.engines.reference_intel.profile_builder import save_profile as save_ref_profile  # noqa: E402
from app.main import app  # noqa: E402


class TestPhase4EditingDecisions(unittest.TestCase):
    client: TestClient

    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        _TEMP_DIR.cleanup()

    def _seed_project_with_profiles(self, with_ref: bool = True) -> tuple[str, str, str | None]:
        r = self.client.post("/api/v1/projects", json={"name": "Decision Proj"})
        self.assertEqual(r.status_code, 201)
        pid = r.json()["id"]
        now = utc_now()

        fp_id = str(uuid.uuid4())
        fp = FootageAnalysisProfile(
            profile_id=fp_id,
            project_id=pid,
            profile_name="Raw Seed",
            source_asset_ids=["asset-a", "asset-dup"],
            video_metadata=[
                RawVideoMetadata(asset_id="asset-a", filename="a.mp4", duration_sec=10.0, has_audio=True),
                RawVideoMetadata(asset_id="asset-dup", filename="dup.mp4", duration_sec=10.0, has_audio=True),
            ],
            shots=[
                ShotInfo(shot_id="s1", asset_id="asset-a", index=1, start_sec=0.0, end_sec=4.0, duration_sec=4.0, length_category="medium", motion_category="low", quality_flag="good", brightness=0.5, contrast=0.4),
                ShotInfo(shot_id="s2", asset_id="asset-a", index=2, start_sec=4.0, end_sec=6.0, duration_sec=2.0, length_category="medium", motion_category="high", quality_flag="good", brightness=0.55, contrast=0.5),
                ShotInfo(shot_id="s3", asset_id="asset-a", index=3, start_sec=6.0, end_sec=8.0, duration_sec=2.0, length_category="medium", quality_flag="poor", issues=["possible_underexposure"]),
                ShotInfo(shot_id="s4", asset_id="asset-dup", index=4, start_sec=0.0, end_sec=4.0, duration_sec=4.0, quality_flag="good"),
            ],
            audio_analyses=[
                FootageAudioAnalysis(
                    asset_id="asset-a",
                    has_audio=True,
                    silence_intervals=[TimeInterval(start_sec=1.0, end_sec=2.0, duration_sec=1.0)],
                    silence_ratio=0.1,
                )
            ],
            duplicates=[DuplicateMatch(asset_id_a="asset-a", asset_id_b="asset-dup", match_type="exact_duplicate", similarity=1.0)],
            created_at=now,
            updated_at=now,
        )
        save_footage_profile(fp)

        rp_id = None
        if with_ref:
            rp_id = str(uuid.uuid4())
            rp = ReferenceStyleProfile(
                profile_id=rp_id,
                project_id=pid,
                profile_name="Warm Fast Ref",
                source_asset_ids=["ref-1"],
                scene_statistics=SceneStatistics(total_cuts=4, total_scenes=5, average_scene_duration_sec=1.6, cuts_per_minute=30.0),
                editing_pace=EditingPace(classification="fast", cuts_per_minute=30.0, confidence=0.85),
                colour_profile=ColorProfile(
                    sampled_frame_count=6,
                    warm_cool_tendency="warm",
                    warmth_score=0.22,
                    average_brightness=0.52,
                    contrast_estimate=0.55,
                    dominant_palette=[PaletteColor(hex="#D08040", rgb=[208, 128, 64], share=0.6)],
                ),
                transition_profile=TransitionProfile(abrupt_cut_count=4, dominant_transition="hard_cut"),
                audio_profile=AudioProfile(has_audio=True, integrated_loudness_lufs=-14.5, estimated_bpm=120.0),
                created_at=now,
                updated_at=now,
            )
            save_ref_profile(rp)

        return pid, fp_id, rp_id

    def test_01_cinematic_instruction_and_rejections(self) -> None:
        pid, fp_id, rp_id = self._seed_project_with_profiles(with_ref=True)
        plan = generate_editing_plan(pid, "Create a professional cinematic edit.", fp_id, rp_id)
        self.assertEqual(plan.editing_objective, "cinematic")
        self.assertEqual(plan.pacing_recommendation.target_pace, "slow")
        self.assertEqual(len(plan.selected_shots), 2)
        self.assertEqual(len(plan.rejected_shots), 2)  # underexposed + exact duplicate
        self.assertTrue(plan.style_matching.reference_profile_used)
        self.assertTrue(any("underexposure" in r.reason.lower() for r in plan.rejected_shots))

    def test_02_fast_paced_and_documentary_and_silence(self) -> None:
        pid, fp_id, rp_id = self._seed_project_with_profiles(with_ref=True)
        fast = generate_editing_plan(pid, "Make this video fast-paced and remove silent portions.", fp_id, rp_id)
        self.assertEqual(fast.editing_objective, "fast_paced")
        self.assertEqual(fast.pacing_recommendation.target_pace, "fast")
        self.assertTrue(fast.audio_recommendation.remove_silence_recommended)

        doc = generate_editing_plan(pid, "Give the video a documentary style.", fp_id, rp_id)
        self.assertEqual(doc.editing_objective, "documentary")

    def test_03_missing_reference_profile_handled_honestly(self) -> None:
        pid, fp_id, _ = self._seed_project_with_profiles(with_ref=False)
        plan = generate_editing_plan(pid, "Use the best shots first.", fp_id, None)
        self.assertFalse(plan.style_matching.reference_profile_used)
        self.assertTrue(any("no reference" in w.lower() for w in plan.warnings))

    def test_04_missing_footage_profile_raises_and_api_400(self) -> None:
        r = self.client.post("/api/v1/projects", json={"name": "Empty Proj"})
        pid = r.json()["id"]
        resp = self.client.post("/api/v1/editing/plan", json={"project_id": pid, "user_instruction": "Make a cinematic edit"})
        self.assertEqual(resp.status_code, 400)

    def test_05_api_create_list_get_plan(self) -> None:
        pid, fp_id, rp_id = self._seed_project_with_profiles(with_ref=True)
        r_create = self.client.post(
            "/api/v1/editing/plan",
            json={
                "project_id": pid,
                "user_instruction": "Use the reference video's colour style.",
                "footage_profile_id": fp_id,
                "reference_profile_id": rp_id,
            },
        )
        self.assertEqual(r_create.status_code, 201, r_create.text)
        plan_id = r_create.json()["plan_id"]

        r_list = self.client.get("/api/v1/editing/plans", params={"project_id": pid})
        self.assertEqual(r_list.status_code, 200)
        self.assertEqual(len(r_list.json()["plans"]), 1)

        r_get = self.client.get(f"/api/v1/editing/plans/{plan_id}")
        self.assertEqual(r_get.status_code, 200)
        self.assertEqual(r_get.json()["approval_status"], "pending")


if __name__ == "__main__":
    unittest.main()

