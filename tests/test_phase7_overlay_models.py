"""Tests for Phase 7 overlay models, validation & cache key invalidation."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_p7_models_")
os.environ["FRAMELAB_DATA_ROOT"] = str(Path(_TEMP_DIR.name) / "data")
os.environ["FRAMELAB_DB_PATH"] = str(Path(_TEMP_DIR.name) / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from pydantic import ValidationError  # noqa: E402

from app.engines.overlays.cache_manager import compute_overlay_cache_key  # noqa: E402
from app.engines.overlays.models import OverlayCreateRequest, OverlaySpec  # noqa: E402
from app.engines.overlays.templates import TEMPLATES  # noqa: E402


class TestPhase7OverlayModels(unittest.TestCase):
    @classmethod
    def tearDownClass(cls) -> None:
        _TEMP_DIR.cleanup()

    def test_01_validation_rejects_bad_ranges_and_presets(self) -> None:
        with self.assertRaises(ValidationError):
            OverlayCreateRequest(start_ms=-10, duration_ms=1000)
        with self.assertRaises(ValidationError):
            OverlayCreateRequest(start_ms=0, duration_ms=0)
        with self.assertRaises(ValidationError):
            OverlayCreateRequest(animation_preset="unsupported_fx")  # type: ignore[arg-type]

    def test_02_templates_cover_all_required_types(self) -> None:
        for t in (
            "minimal_title", "cinematic_title", "documentary_title", "news_headline",
            "youtube_title", "educational_title", "chapter_heading", "lower_third",
            "quote_card", "subtitle_style", "section_transition",
        ):
            self.assertIn(t, TEMPLATES)

    def test_03_cache_key_invalidates_on_any_change(self) -> None:
        base = OverlaySpec(
            id="ov-1", project_id="p-1", text="Hello", start_ms=0, duration_ms=2000,
            created_at="2026-01-01T00:00:00Z", updated_at="2026-01-01T00:00:00Z",
        )
        k1 = compute_overlay_cache_key(base, 640, 360, 24)
        k2 = compute_overlay_cache_key(base.model_copy(update={"text": "Updated"}), 640, 360, 24)
        k3 = compute_overlay_cache_key(base, 1280, 720, 24)
        self.assertNotEqual(k1, k2)
        self.assertNotEqual(k1, k3)


if __name__ == "__main__":
    unittest.main()

