"""Tests for Phase 7 UTF-8 SRT parser (English & Tamil Unicode, honest no word-timing invention)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app.engines.overlays.srt_parser import parse_srt  # noqa: E402


class TestPhase7Captions(unittest.TestCase):
    def test_01_parse_english_and_tamil_srt(self) -> None:
        sample = """1
00:00:00,000 --> 00:00:02,500
வணக்கம் நண்பர்களே!

2
00:00:02,600 --> 00:00:05,000
Welcome to FrameLab AI Editor.
"""
        cues = parse_srt(sample)
        self.assertEqual(len(cues), 2)
        self.assertEqual(cues[0].text, "வணக்கம் நண்பர்களே!")
        self.assertEqual((cues[0].start_ms, cues[0].end_ms), (0, 2500))
        self.assertIsNone(cues[0].words)  # Honest: no invented word timings
        self.assertEqual(cues[1].text, "Welcome to FrameLab AI Editor.")
        self.assertEqual((cues[1].start_ms, cues[1].end_ms), (2600, 5000))


if __name__ == "__main__":
    unittest.main()

