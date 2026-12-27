"""Tests for Phase 6 FFmpeg command builder & audio mixer graph rules."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app.engines.rendering.audio_mixer import compute_active_audio_tracks  # noqa: E402
from app.engines.rendering.command_builder import build_ffmpeg_command  # noqa: E402
from app.engines.rendering.filter_builder import build_atempo_chain  # noqa: E402
from app.engines.rendering.models import ResolvedClipMedia, resolve_render_profile  # noqa: E402
from app.engines.timeline.models import Timeline, TimelineClip, Track  # noqa: E402


class TestPhase6CommandBuilder(unittest.TestCase):
    def test_01_atempo_chain_extreme_speeds(self) -> None:
        self.assertEqual(build_atempo_chain(1.0), [])
        self.assertEqual(build_atempo_chain(2.0), ["atempo=2.0000"])
        self.assertEqual(build_atempo_chain(4.0), ["atempo=2.0", "atempo=2.0000"])
        self.assertEqual(build_atempo_chain(0.25), ["atempo=0.5", "atempo=0.5000"])

    def test_02_mute_and_solo_track_logic(self) -> None:
        tracks = [
            Track(id="V1", name="V1", track_type="video", order_index=0, visible=True, muted=False),
            Track(id="A1", name="A1", track_type="audio", order_index=1, muted=False, solo=True),
            Track(id="A2", name="A2", track_type="audio", order_index=2, muted=False, solo=False),
            Track(id="A3", name="A3", track_type="audio", order_index=3, muted=True, solo=True),
        ]
        active = compute_active_audio_tracks(tracks)
        self.assertEqual(active, {"A1"})

    def test_03_build_command_with_video_and_audio_filters(self) -> None:
        tl = Timeline(
            timeline_id="tl-1",
            project_id="p-1",
            tracks=[
                Track(id="V1", name="Main", track_type="video", order_index=0, visible=True),
                Track(id="A1", name="Audio", track_type="audio", order_index=1),
            ],
            clips=[
                TimelineClip(
                    id="c1", track_id="V1", media_asset_id="m1", clip_type="video",
                    source_in_ms=0, source_out_ms=2000, timeline_start_ms=0, duration_ms=1000, playback_speed=2.0,
                    effects={"fade_in_ms": 200},
                )
            ],
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
        resolved = {
            "c1": ResolvedClipMedia(
                clip_id="c1", track_id="V1", media_asset_id="m1", file_path="/tmp/in.mp4",
                role="raw", clip_type="video", duration_sec=2.0, has_video=True, has_audio=True,
            )
        }
        with tempfile.TemporaryDirectory() as td:
            cmd, meta = build_ffmpeg_command(tl, resolved, resolve_render_profile("preview"), Path(td) / "out.mp4")
        self.assertIn("libx264", cmd)
        self.assertIn("aac", cmd)
        self.assertEqual(meta["total_duration_ms"], 1000)
        self.assertTrue(meta["expected_audio"])
        self.assertIn("atempo=2.0000", meta["filter_graph"])
        self.assertIn("fade=t=in", meta["filter_graph"])


if __name__ == "__main__":
    unittest.main()

