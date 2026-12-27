"""Automated unit & integration tests for FrameLab Phase 3 — Reference Video Intelligence Engine.

Uses tiny synthetic FFmpeg-generated videos in an isolated temp directory (no downloads, no Whisper).
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

_TEMP_DIR = tempfile.TemporaryDirectory(prefix="framelab_phase3_test_")
_TEMP_ROOT = Path(_TEMP_DIR.name)
os.environ["FRAMELAB_DATA_ROOT"] = str(_TEMP_ROOT / "data")
os.environ["FRAMELAB_DB_PATH"] = str(_TEMP_ROOT / "data" / "editor.sqlite")

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from app import config  # noqa: E402
from app.db.database import init_db, utc_now  # noqa: E402
from app.engines.reference_intel.analyzer import analyze_single_video  # noqa: E402
from app.engines.reference_intel.audio_analysis import analyze_audio  # noqa: E402
from app.engines.reference_intel.caption_analysis import analyze_captions  # noqa: E402
from app.engines.reference_intel.color_analysis import analyze_colors  # noqa: E402
from app.engines.reference_intel.motion_analysis import analyze_motion  # noqa: E402
from app.engines.reference_intel.models import PaceThresholds  # noqa: E402
from app.engines.reference_intel.scene_detection import compute_scene_statistics, detect_scenes  # noqa: E402
from app.engines.reference_intel.transition_analysis import analyze_transitions  # noqa: E402
from app.main import app  # noqa: E402


def _ffmpeg_bin() -> str:
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg is required for Phase 3 tests.")
    return ff


def _run_ff(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg failed: {proc.stderr[-500:]}")


def _make_multiscene_mp4(dest: Path) -> Path:
    """Create a 4.0s video with hard colour cuts at 1s, 2s, 3s (red -> green -> blue -> orange) + tone/silence audio."""
    ff = _ffmpeg_bin()
    vf = (
        "color=c=#101010:s=320x180:d=1.0:r=24[v0];"
        "color=c=#F0F0F0:s=320x180:d=1.0:r=24[v1];"
        "color=c=#1030A0:s=320x180:d=1.0:r=24[v2];"
        "color=c=#F5D040:s=320x180:d=1.0:r=24[v3];"
        "[v0][v1][v2][v3]concat=n=4:v=1:a=0[vout]"
    )
    # 1.5s tone, 1.0s silence, 1.5s tone
    af = (
        "sine=frequency=440:duration=1.5[a0];"
        "anullsrc=r=44100:cl=mono:d=1.0[a1];"
        "sine=frequency=660:duration=1.5[a2];"
        "[a0][a1][a2]concat=n=3:v=0:a=1[aout]"
    )
    _run_ff([
        ff, "-y",
        "-filter_complex", f"{vf};{af}",
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest",
        str(dest),
    ])
    return dest


def _make_silent_video_only_mp4(dest: Path) -> Path:
    """Create a 2.0s warm video with NO audio stream."""
    ff = _ffmpeg_bin()
    _run_ff([
        ff, "-y",
        "-f", "lavfi", "-i", "color=c=#CC6622:s=320x180:d=2.0:r=24",
        "-an",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(dest),
    ])
    return dest


def _make_fade_in_out_mp4(dest: Path) -> Path:
    """Create a 3.0s bright video that fades in from black and fades out to black."""
    ff = _ffmpeg_bin()
    _run_ff([
        ff, "-y",
        "-f", "lavfi", "-i", "color=c=#EEEEEE:s=320x180:d=3.0:r=24",
        "-vf", "fade=t=in:st=0:d=0.8,fade=t=out:st=2.2:d=0.8",
        "-an",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(dest),
    ])
    return dest


def _make_rhythmic_audio_mp4(dest: Path) -> Path:
    """Create a 6.0s video with a clear 120 BPM click track for BPM estimation."""
    import numpy as np
    import soundfile as sf

    sr = 22050
    dur = 6.0
    t = np.linspace(0, dur, int(sr * dur), endpoint=False)
    sig = np.zeros_like(t)
    # 120 BPM = beat every 0.5s
    for beat_t in np.arange(0.0, dur, 0.5):
        idx = int(beat_t * sr)
        burst_len = min(int(0.04 * sr), len(sig) - idx)
        if burst_len > 0:
            env = np.linspace(1.0, 0.0, burst_len)
            sig[idx : idx + burst_len] = 0.8 * env * np.sin(2 * np.pi * 880 * np.arange(burst_len) / sr)
    wav_path = _TEMP_ROOT / "click_120bpm.wav"
    sf.write(str(wav_path), sig.astype(np.float32), sr)

    ff = _ffmpeg_bin()
    _run_ff([
        ff, "-y",
        "-f", "lavfi", "-i", "color=c=#3366CC:s=320x180:d=6.0:r=24",
        "-i", str(wav_path),
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest",
        str(dest),
    ])
    return dest


def _make_solid_frame(path: Path, rgb: tuple[int, int, int]) -> Path:
    Image.new("RGB", (160, 90), color=rgb).save(path, format="PNG")
    return path


class TestPhase3ReferenceIntel(unittest.TestCase):
    client: TestClient
    multi_mp4: Path
    no_audio_mp4: Path
    fade_mp4: Path
    rhythm_mp4: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.multi_mp4 = _make_multiscene_mp4(_TEMP_ROOT / "multiscene.mp4")
        cls.no_audio_mp4 = _make_silent_video_only_mp4(_TEMP_ROOT / "no_audio.mp4")
        cls.fade_mp4 = _make_fade_in_out_mp4(_TEMP_ROOT / "fade.mp4")
        cls.rhythm_mp4 = _make_rhythmic_audio_mp4(_TEMP_ROOT / "rhythm_120.mp4")
        cls.client = TestClient(app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        _TEMP_DIR.cleanup()

    def _create_project(self, name: str = "Phase3 Proj") -> str:
        r = self.client.post("/api/v1/projects", json={"name": name})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["id"]

    def _upload_ref(self, pid: str, path: Path) -> str:
        with path.open("rb") as fh:
            r = self.client.post(
                f"/api/v1/projects/{pid}/media",
                data={"role": "reference"},
                files={"file": (path.name, fh, "video/mp4")},
            )
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["id"]

    def _wait_job(self, jid: str, timeout: float = 30.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            r = self.client.get(f"/api/v1/jobs/{jid}")
            self.assertEqual(r.status_code, 200)
            data = r.json()
            if data["status"] in {"completed", "failed", "cancelled"}:
                return data
            time.sleep(0.15)
        self.fail(f"Job {jid} did not finish within {timeout}s")

    def test_01_scene_statistics_and_pace_thresholds(self) -> None:
        stats, pace = compute_scene_statistics(
            [1.0, 2.0, 3.0],
            duration_sec=4.0,
            thresholds=PaceThresholds(very_fast_max_sec=1.5, fast_max_sec=3.0, moderate_max_sec=6.0),
        )
        self.assertEqual(stats.total_cuts, 3)
        self.assertEqual(stats.total_scenes, 4)
        self.assertEqual(stats.average_scene_duration_sec, 1.0)
        self.assertEqual(stats.median_scene_duration_sec, 1.0)
        self.assertEqual(stats.cuts_per_minute, 45.0)
        self.assertEqual(pace.classification, "very_fast")

        # Slow pace check
        _, slow_pace = compute_scene_statistics([10.0], duration_sec=20.0)
        self.assertEqual(slow_pace.classification, "slow")

    def test_02_scene_detection_on_real_multiscene_video(self) -> None:
        stats, pace, events = detect_scenes(self.multi_mp4, duration_sec=4.0, threshold=10.0)
        self.assertGreaterEqual(stats.total_cuts, 3)
        self.assertGreater(len(events), 0)
        self.assertIn(pace.classification, ("very_fast", "fast"))

    def test_03_color_analysis_warm_vs_cool(self) -> None:
        warm_f = _make_solid_frame(_TEMP_ROOT / "warm.png", (230, 120, 40))
        cool_f = _make_solid_frame(_TEMP_ROOT / "cool.png", (30, 90, 220))
        wp = analyze_colors([warm_f])
        cp = analyze_colors([cool_f])
        self.assertEqual(wp.warm_cool_tendency, "warm")
        self.assertEqual(cp.warm_cool_tendency, "cool")
        self.assertGreaterEqual(len(wp.dominant_palette), 1)
        self.assertIsNotNone(wp.average_brightness)

    def test_04_motion_analysis_static_vs_high(self) -> None:
        a = _make_solid_frame(_TEMP_ROOT / "m_a.png", (20, 20, 20))
        b = _make_solid_frame(_TEMP_ROOT / "m_b.png", (20, 20, 20))
        c = _make_solid_frame(_TEMP_ROOT / "m_c.png", (240, 240, 240))
        static_prof = analyze_motion([(0.0, a), (1.0, b)])
        high_prof = analyze_motion([(0.0, a), (1.0, c)])
        self.assertEqual(static_prof.static_section_ratio, 1.0)
        self.assertEqual(high_prof.high_motion_section_ratio, 1.0)

    def test_05_transition_uncertainty_and_fade_detection(self) -> None:
        # Low scdet score -> honest `unknown`
        t_unk = analyze_transitions([], [1.0], scdet_events=[{"time": 1.0, "score": 11.0}])
        self.assertEqual(t_unk.unknown_count, 1)
        self.assertEqual(t_unk.candidates[0].transition_type, "unknown")

        # Fade-in & fade-out frames
        dark = _make_solid_frame(_TEMP_ROOT / "t_dark.png", (5, 5, 5))
        bright = _make_solid_frame(_TEMP_ROOT / "t_bright.png", (230, 230, 230))
        t_fade = analyze_transitions([(0.0, dark), (1.0, bright), (2.0, bright), (3.0, dark)], [])
        self.assertTrue(t_fade.fade_in_detected)
        self.assertTrue(t_fade.fade_out_detected)

    def test_06_audio_loudness_silence_missing_and_bpm(self) -> None:
        aud_dir = _TEMP_ROOT / "aud_work"
        aud_dir.mkdir(exist_ok=True)

        # Tone + silence video
        prof = analyze_audio(self.multi_mp4, has_audio=True, audio_duration_sec=4.0, tmp_dir=aud_dir)
        self.assertTrue(prof.has_audio)
        self.assertIsNotNone(prof.integrated_loudness_lufs)
        self.assertGreaterEqual(len(prof.silence_intervals), 1)
        self.assertIsNotNone(prof.rms_energy_mean)

        # Missing audio stream
        no_aud = analyze_audio(self.no_audio_mp4, has_audio=False, audio_duration_sec=None, tmp_dir=aud_dir)
        self.assertFalse(no_aud.has_audio)
        self.assertIsNone(no_aud.integrated_loudness_lufs)
        self.assertIsNone(no_aud.estimated_bpm)

        # Rhythmic 120 BPM click track
        rhythm_prof = analyze_audio(self.rhythm_mp4, has_audio=True, audio_duration_sec=6.0, tmp_dir=aud_dir)
        self.assertTrue(rhythm_prof.has_audio)
        if rhythm_prof.estimated_bpm is not None:
            self.assertGreater(rhythm_prof.estimated_bpm, 50.0)
            self.assertLess(rhythm_prof.estimated_bpm, 200.0)
        else:
            self.assertTrue(len(rhythm_prof.bpm_note) > 0)

    def test_07_caption_heuristic_honest_reporting(self) -> None:
        fp = _TEMP_ROOT / "cap_test.png"
        img = Image.new("RGB", (320, 180), color=(20, 20, 30))
        draw = ImageDraw.Draw(img)
        # Simulated bottom high-contrast text stripes
        for x in range(40, 280, 10):
            draw.rectangle([x, 140, x + 5, 165], fill=(255, 255, 255))
        img.save(fp, format="PNG")
        cap = analyze_captions([fp])
        self.assertFalse(cap.ocr_available)
        self.assertIsNone(cap.font_family_identified)
        self.assertTrue(cap.text_presence_detected)
        self.assertEqual(cap.approx_location, "bottom")

    def test_08_missing_or_corrupt_video_raises(self) -> None:
        work = _TEMP_ROOT / "corrupt_work"
        work.mkdir(exist_ok=True)
        with self.assertRaises(FileNotFoundError):
            analyze_single_video("a1", "missing.mp4", _TEMP_ROOT / "does_not_exist.mp4", 0, work)

        bad = _TEMP_ROOT / "corrupt.mp4"
        bad.write_bytes(b"not-a-valid-video-container")
        with self.assertRaises(ValueError):
            analyze_single_video("a2", "corrupt.mp4", bad, 27, work)

    def test_09_end_to_end_multi_ref_profile_persistence_and_patch(self) -> None:
        pid = self._create_project("E2E Ref Project")
        aid1 = self._upload_ref(pid, self.multi_mp4)
        aid2 = self._upload_ref(pid, self.no_audio_mp4)

        r_job = self.client.post(
            "/api/v1/reference/analyse",
            json={"project_id": pid, "asset_ids": [aid1, aid2], "profile_name": "Multi Ref Style"},
        )
        self.assertEqual(r_job.status_code, 202, r_job.text)
        jid = r_job.json()["id"]

        final = self._wait_job(jid)
        self.assertEqual(final["status"], "completed", final.get("error_message"))
        self.assertFalse(final["result"]["placeholder"])
        prof_id = final["result"]["profile_id"]

        # Verify expected progress stages emitted
        ev_resp = self.client.get(f"/api/v1/jobs/{jid}/events")
        self.assertEqual(ev_resp.status_code, 200)
        stages = {e["data"].get("stage") for e in ev_resp.json()["events"] if e["data"].get("stage")}
        for expected_stage in ("validating_reference", "probing_video", "detecting_scenes", "analysing_colours", "analysing_audio", "building_profile", "saving_profile"):
            self.assertIn(expected_stage, stages)

        # Profile saved on disk under data/projects/{pid}/profiles/{prof_id}.json
        prof_file = config.PROJECTS_ROOT / pid / "profiles" / f"{prof_id}.json"
        self.assertTrue(prof_file.is_file())

        # Temporary analysis frames cleaned up on success
        self.assertFalse((config.TMP_ROOT / jid).exists())

        # GET list & single
        r_list = self.client.get("/api/v1/reference/profiles", params={"project_id": pid})
        self.assertEqual(r_list.status_code, 200)
        self.assertEqual(len(r_list.json()["profiles"]), 1)

        r_get = self.client.get(f"/api/v1/reference/profiles/{prof_id}")
        self.assertEqual(r_get.status_code, 200)
        prof_data = r_get.json()
        self.assertEqual(prof_data["profile_name"], "Multi Ref Style")
        self.assertEqual(len(prof_data["source_asset_ids"]), 2)
        self.assertEqual(prof_data["engine_version"], "3.0.0")

        # Home screen now reports reference_status == 'analysed'
        r_home = self.client.get(f"/api/v1/projects/{pid}/home")
        self.assertEqual(r_home.json()["reference_status"], "analysed")

        # PATCH editing
        r_patch = self.client.patch(
            f"/api/v1/reference/profiles/{prof_id}",
            json={"profile_name": "Renamed Style", "editing_pace": {"classification": "fast"}},
        )
        self.assertEqual(r_patch.status_code, 200, r_patch.text)
        self.assertEqual(r_patch.json()["profile_name"], "Renamed Style")
        self.assertEqual(r_patch.json()["editing_pace"]["classification"], "fast")

        # Verify persisted to disk JSON as well
        disk_data = json.loads(prof_file.read_text(encoding="utf-8"))
        self.assertEqual(disk_data["profile_name"], "Renamed Style")

    def test_10_database_migration_v1_to_v2_preserves_data(self) -> None:
        mig_db = _TEMP_ROOT / "mig_v1_to_v2.sqlite"
        conn = sqlite3.connect(str(mig_db))
        conn.executescript(
            """
            CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
            CREATE TABLE projects (
              id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
              aspect_ratio TEXT NOT NULL DEFAULT '16:9', resolution TEXT NOT NULL DEFAULT '1080p',
              fps INTEGER NOT NULL DEFAULT 30, status TEXT NOT NULL DEFAULT 'draft',
              selected_video_asset_id TEXT, timeline_json TEXT NOT NULL, edit_plan_json TEXT NOT NULL,
              created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            """
        )
        now = utc_now()
        conn.execute("INSERT INTO schema_migrations (version, applied_at) VALUES (1, ?)", (now,))
        conn.execute(
            "INSERT INTO projects (id, name, timeline_json, edit_plan_json, created_at, updated_at) VALUES (?, ?, '{}', '{}', ?, ?)",
            ("99999999-9999-4999-8999-999999999999", "Legacy v1 Project", now, now),
        )
        conn.commit()
        conn.close()

        # Run migration
        init_db(mig_db)

        conn2 = sqlite3.connect(str(mig_db))
        try:
            ver = conn2.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
            self.assertGreaterEqual(ver, 2)
            row = conn2.execute("SELECT name FROM projects WHERE id = '99999999-9999-4999-8999-999999999999'").fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], "Legacy v1 Project")
            tables = {r[0] for r in conn2.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            self.assertIn("reference_profiles", tables)
        finally:
            conn2.close()


if __name__ == "__main__":
    unittest.main()

