"""Tests for Phase 6 export validation & temporary-file cleanup."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_p6_val_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app import config  # noqa: E402
from app.engines.rendering.cleanup_manager import cleanup_render_tmp  # noqa: E402
from app.engines.rendering.models import resolve_render_profile  # noqa: E402
from app.engines.rendering.render_validator import validate_rendered_output  # noqa: E402


def _make_valid_mp4(dest: Path) -> Path:
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg required")
    subprocess.run(
        [
            ff, "-y",
            "-f", "lavfi", "-i", "color=c=blue:s=640x360:d=1.0:r=24",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1.0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(dest),
        ],
        capture_output=True, check=True, timeout=30,
    )
    return dest


class TestPhase6RenderValidation(unittest.TestCase):
    @classmethod
    def tearDownClass(cls) -> None:
        _TEMP_DIR.cleanup()

    def test_01_valid_and_invalid_outputs(self) -> None:
        prof = resolve_render_profile("preview")
        good = _make_valid_mp4(_TEMP_ROOT / "good.mp4")
        rep = validate_rendered_output(good, prof, expected_duration_ms=1000, expected_audio=True)
        self.assertTrue(rep.valid, rep.errors)
        self.assertTrue(rep.decode_ok)
        self.assertEqual((rep.width, rep.height), (640, 360))

        # Missing file
        rep_missing = validate_rendered_output(_TEMP_ROOT / "missing.mp4", prof, 1000, True)
        self.assertFalse(rep_missing.valid)

        # Empty file
        empty = _TEMP_ROOT / "empty.mp4"
        empty.write_bytes(b"")
        self.assertFalse(validate_rendered_output(empty, prof, 1000, True).valid)

        # Resolution mismatch
        rep_res = validate_rendered_output(good, resolve_render_profile("standard"), 1000, True)
        self.assertFalse(rep_res.valid)

    def test_02_cleanup_manager_preserves_failed_job_tmp(self) -> None:
        jid = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        tdir = config.TMP_ROOT / jid
        tdir.mkdir(parents=True, exist_ok=True)
        (tdir / "ffmpeg_stderr.log").write_text("diag", encoding="utf-8")

        # Failed job keeps tmp diagnostics
        self.assertFalse(cleanup_render_tmp(jid, success=False))
        self.assertTrue(tdir.is_dir())

        # Successful job removes only its own tmp directory
        self.assertTrue(cleanup_render_tmp(jid, success=True))
        self.assertFalse(tdir.exists())


if __name__ == "__main__":
    unittest.main()

