"""Tests for Phase 6 render profile models & presets."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app.engines.rendering.models import resolve_render_profile  # noqa: E402
from app.engines.rendering.progress_tracker import RenderProgressParser  # noqa: E402


class TestPhase6RenderModels(unittest.TestCase):
    def test_01_presets_and_even_dimensions(self) -> None:
        prev = resolve_render_profile("preview")
        self.assertEqual((prev.width, prev.height, prev.fps), (640, 360, 24))
        std = resolve_render_profile("standard")
        self.assertEqual((std.width, std.height, std.video_codec, std.audio_codec), (1280, 720, "libx264", "aac"))
        hq = resolve_render_profile("high_quality")
        self.assertEqual((hq.width, hq.height), (1920, 1080))
        custom = resolve_render_profile("custom", {"width": 853, "height": 479})
        self.assertEqual((custom.width % 2, custom.height % 2), (0, 0))

    def test_02_progress_parser_real_ffmpeg_lines(self) -> None:
        parser = RenderProgressParser(total_duration_ms=10000)
        self.assertIsNone(parser.feed_line("frame=25"))
        res = parser.feed_line("out_time_us=5000000")
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res[0], 50)
        res2 = parser.feed_line("out_time_ms=10500000")
        self.assertIsNotNone(res2)
        assert res2 is not None
        self.assertEqual(res2[0], 99)


if __name__ == "__main__":
    unittest.main()

