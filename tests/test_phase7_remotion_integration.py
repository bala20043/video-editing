"""Tests for Phase 7 real Remotion availability, alpha rendering, Tamil text & FFmpeg composition."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_p7_remotion_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app.engines.overlays.compositor import compose_overlays_onto_video  # noqa: E402
from app.engines.overlays.models import FontConfig, OverlaySpec  # noqa: E402
from app.engines.overlays.remotion_runner import (  # noqa: E402
    remotion_available,
    render_overlay_asset,
    verify_alpha_channel,
)


def _make_base_mp4(dest: Path) -> Path:
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg required")
    subprocess.run(
        [
            ff, "-y",
            "-f", "lavfi", "-i", "color=c=#1E3A8A:s=640x360:d=1.5:r=24",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(dest),
        ],
        capture_output=True, check=True, timeout=30,
    )
    return dest


class TestPhase7RemotionIntegration(unittest.TestCase):
    @classmethod
    def tearDownClass(cls) -> None:
        _TEMP_DIR.cleanup()

    def test_01_remotion_installed(self) -> None:
        self.assertTrue(remotion_available())

    def test_02_real_tamil_transparent_overlay_and_ffmpeg_composition(self) -> None:
        spec = OverlaySpec(
            id="11111111-1111-4111-8111-111111111111",
            project_id="22222222-2222-4222-8222-222222222222",
            overlay_type="title",
            template="educational_title",
            start_ms=0,
            duration_ms=1000,
            text="வணக்கம் FrameLab",
            font=FontConfig(family="Nirmala UI", size_px=42, weight=700, align="center"),
            background_opacity=0.6,
            created_at="2026-01-01T00:00:00Z",
            updated_at="2026-01-01T00:00:00Z",
        )
        ov_path = render_overlay_asset(
            spec, width=640, height=360, fps=24, work_dir=_TEMP_ROOT / "ov_work", codec="vp8", use_cache=True
        )
        self.assertTrue(ov_path.is_file())
        has_alpha, pix_fmt = verify_alpha_channel(ov_path)
        self.assertTrue(has_alpha, f"Expected alpha pixel format, got {pix_fmt}")

        # Compose over base MP4 with audio preserved
        base = _make_base_mp4(_TEMP_ROOT / "base.mp4")
        composed = _TEMP_ROOT / "composed.mp4"
        compose_overlays_onto_video(base, [(spec, ov_path)], composed)
        self.assertTrue(composed.is_file())
        self.assertGreater(composed.stat().st_size, 0)

        # Verify composed output decodes cleanly with FFmpeg
        dec = subprocess.run(
            [shutil.which("ffmpeg") or "ffmpeg", "-v", "error", "-i", str(composed), "-f", "null", "-"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(dec.returncode, 0, dec.stderr)


if __name__ == "__main__":
    unittest.main()

