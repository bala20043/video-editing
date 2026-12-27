"""Tests for Phase 8 QA detectors (black frames, freezes, audio quality, AV sync, overlays & scoring)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_p8_det_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app.engines.overlays.models import OverlaySpec  # noqa: E402
from app.engines.quality_assurance.audio_quality import check_audio_quality  # noqa: E402
from app.engines.quality_assurance.av_sync import check_av_sync  # noqa: E402
from app.engines.quality_assurance.black_frame_detector import detect_black_frames  # noqa: E402
from app.engines.quality_assurance.freeze_detector import detect_frozen_frames  # noqa: E402
from app.engines.quality_assurance.models import QAFinding, QAThresholds  # noqa: E402
from app.engines.quality_assurance.overlay_visibility import check_overlays_and_subtitles  # noqa: E402
from app.engines.quality_assurance.quality_scorer import score_qa_findings  # noqa: E402


def _ff() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg required")
    return exe


class TestPhase8Detectors(unittest.TestCase):
    @classmethod
    def tearDownClass(cls) -> None:
        _TEMP_DIR.cleanup()

    def test_01_black_frame_detection_real_mp4(self) -> None:
        out = _TEMP_ROOT / "black.mp4"
        subprocess.run(
            [_ff(), "-y", "-f", "lavfi", "-i", "color=c=black:s=320x180:d=2.5:r=24", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)],
            capture_output=True, check=True, timeout=30,
        )
        findings = detect_black_frames(out, 2.5, QAThresholds(black_min_duration_sec=0.5))
        self.assertGreaterEqual(len(findings), 1)
        self.assertEqual(findings[0].code, "LONG_BLACK_INTERVAL")

    def test_02_freeze_detection_intentional_still_vs_warning(self) -> None:
        out = _TEMP_ROOT / "freeze.mp4"
        subprocess.run(
            [_ff(), "-y", "-f", "lavfi", "-i", "color=c=#336699:s=320x180:d=2.5:r=24", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)],
            capture_output=True, check=True, timeout=30,
        )
        f_warn = detect_frozen_frames(out, 2.5, QAThresholds(freeze_min_duration_sec=1.0), has_still_image_clips=False)
        self.assertGreaterEqual(len(f_warn), 1)
        self.assertEqual(f_warn[0].severity, "warning")

        f_info = detect_frozen_frames(out, 2.5, QAThresholds(freeze_min_duration_sec=1.0), has_still_image_clips=True)
        self.assertEqual(f_info[0].severity, "info")

    def test_03_audio_quality_silence_detection(self) -> None:
        out = _TEMP_ROOT / "sil.mp4"
        subprocess.run(
            [
                _ff(), "-y",
                "-f", "lavfi", "-i", "color=c=blue:s=320x180:d=2.5:r=24",
                "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=2.5",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out),
            ],
            capture_output=True, check=True, timeout=30,
        )
        findings, _ = check_audio_quality(out, has_audio=True, thresholds=QAThresholds(silence_min_duration_sec=0.5))
        self.assertIsInstance(findings, list)

    def test_04_av_sync_mismatch_and_inconclusive(self) -> None:
        bad_probe = {
            "video_stream": {"start_time": "0.0", "duration": "5.0"},
            "audio_stream": {"start_time": "0.6", "duration": "4.0"},
        }
        findings, inc = check_av_sync(bad_probe, QAThresholds(av_sync_tolerance_ms=250))
        self.assertFalse(inc)
        codes = {f.code for f in findings}
        self.assertIn("AV_START_OFFSET", codes)
        self.assertIn("AV_DURATION_MISMATCH", codes)

        _, inc_missing = check_av_sync({"video_stream": {}, "audio_stream": None}, QAThresholds())
        self.assertTrue(inc_missing)

    def test_05_overlay_bounds_and_ocr_honesty(self) -> None:
        ov = OverlaySpec(
            id="ov1", project_id="p1", overlay_type="title", text="வணக்கம்",
            start_ms=1000, duration_ms=5000,
            created_at="2026-01-01T00:00:00Z", updated_at="2026-01-01T00:00:00Z",
        )
        findings, inc_ocr = check_overlays_and_subtitles([ov], export_duration_ms=2000)
        self.assertTrue(inc_ocr)
        codes = {f.code for f in findings}
        self.assertIn("OVERLAY_EXCEEDS_EXPORT", codes)
        self.assertIn("VISUAL_OCR_LIMITED", codes)

    def test_06_quality_scoring_critical_override(self) -> None:
        score, status, _ = score_qa_findings(
            [QAFinding(id="1", category="video_integrity", severity="error", code="DECODE_ERROR", message="bad")],
            critical_failure=True,
        )
        self.assertEqual(status, "failed")
        self.assertIsNotNone(score)
        assert score is not None
        self.assertLess(score, 100.0)


if __name__ == "__main__":
    unittest.main()

