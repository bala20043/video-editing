"""Lightweight heuristic caption & typography region estimator (no OCR required)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from app.engines.reference_intel.models import CaptionProfile


def _band_edge_score(gray: np.ndarray, y0: int, y1: int) -> tuple[float, float, float]:
    """Return (high-contrast edge density, left-third density, right-third density)."""
    band = gray[y0:y1, :]
    if band.size == 0 or band.shape[1] < 4 or band.shape[0] < 2:
        return 0.0, 0.0, 0.0
    gx = np.abs(np.diff(band, axis=1))
    strong = (gx > 0.28).astype(np.float32)
    density = float(np.mean(strong))
    w = strong.shape[1]
    left = float(np.mean(strong[:, : w // 3]))
    right = float(np.mean(strong[:, (2 * w) // 3 :]))
    return density, left, right


def analyze_captions(frame_paths: list[Path]) -> CaptionProfile:
    """Estimate visible text-region likelihood, location, alignment & contrast heuristics.

    Never claims exact font-family or OCR text recognition when OCR is unavailable.
    """
    if not frame_paths:
        return CaptionProfile(
            text_presence_detected=False,
            ocr_available=False,
            font_family_identified=None,
        )

    zone_hits = {"top": 0, "middle": 0, "bottom": 0}
    left_votes = 0
    center_votes = 0
    right_votes = 0
    text_colors: list[np.ndarray] = []
    contrasts: list[float] = []
    frames_with_text = 0

    for fp in frame_paths:
        with Image.open(fp) as im:
            rgb = np.asarray(im.convert("RGB"), dtype=np.float32) / 255.0
        gray = 0.2126 * rgb[:, :, 0] + 0.7152 * rgb[:, :, 1] + 0.0722 * rgb[:, :, 2]
        h = gray.shape[0]
        if h < 12:
            continue

        zones = {
            "top": (0, int(h * 0.25)),
            "middle": (int(h * 0.35), int(h * 0.65)),
            "bottom": (int(h * 0.72), h),
        }
        best_zone = None
        best_score = 0.0
        best_lr = (0.0, 0.0)
        for zname, (y0, y1) in zones.items():
            d, l_d, r_d = _band_edge_score(gray, y0, y1)
            if d > best_score:
                best_score = d
                best_zone = zname
                best_lr = (l_d, r_d)

        # Conservative threshold to avoid mistaking noisy backgrounds for captions
        if best_zone and best_score >= 0.065:
            frames_with_text += 1
            zone_hits[best_zone] += 1
            l_d, r_d = best_lr
            if abs(l_d - r_d) <= 0.025:
                center_votes += 1
            elif l_d > r_d:
                left_votes += 1
            else:
                right_votes += 1

            y0, y1 = zones[best_zone]
            band_rgb = rgb[y0:y1, :, :]
            band_gray = gray[y0:y1, :]
            # Foreground approximation: brightest 10% pixels if band is dark, else darkest 10%
            p10, p90 = float(np.percentile(band_gray, 10)), float(np.percentile(band_gray, 90))
            if float(np.mean(band_gray)) < 0.5:
                mask = band_gray >= p90
            else:
                mask = band_gray <= p10
            if np.any(mask):
                fg = np.mean(band_rgb[mask], axis=0) * 255.0
                text_colors.append(fg)
            contrasts.append(round((p90 + 0.05) / (p10 + 0.05), 2))

    presence_ratio = round(frames_with_text / len(frame_paths), 4)
    detected = presence_ratio >= 0.25

    if not detected:
        approx_loc = "none"
        bbox = None
        align = "unknown"
        text_hex = None
        bg_contrast = None
    else:
        active_zones = [k for k, v in zone_hits.items() if v > 0]
        if len(active_zones) > 1 and max(zone_hits.values()) / max(1, frames_with_text) < 0.6:
            approx_loc = "mixed"
            bbox = None
        else:
            approx_loc = max(zone_hits, key=lambda k: zone_hits[k])
            if approx_loc == "top":
                bbox = {"x": 0.1, "y": 0.05, "w": 0.8, "h": 0.18}
            elif approx_loc == "middle":
                bbox = {"x": 0.1, "y": 0.38, "w": 0.8, "h": 0.24}
            else:
                bbox = {"x": 0.1, "y": 0.74, "w": 0.8, "h": 0.20}

        if center_votes >= max(left_votes, right_votes):
            align = "center"
        elif left_votes > right_votes:
            align = "left"
        else:
            align = "right"

        if text_colors:
            mean_rgb = np.mean(np.vstack(text_colors), axis=0)
            text_hex = "#{:02X}{:02X}{:02X}".format(int(mean_rgb[0]), int(mean_rgb[1]), int(mean_rgb[2]))
        else:
            text_hex = None
        bg_contrast = round(float(np.mean(contrasts)), 2) if contrasts else None

    return CaptionProfile(
        text_presence_detected=detected,
        text_presence_ratio=presence_ratio,
        approx_location=approx_loc,  # type: ignore[arg-type]
        caption_region_bbox_norm=bbox,
        alignment_tendency=align,  # type: ignore[arg-type]
        approx_text_color_hex=text_hex,
        background_contrast_ratio=bg_contrast,
        ocr_available=False,
        font_family_identified=None,
        notes=(
            "Estimated using edge-density and contrast heuristics on sampled frames. "
            "Exact text transcription and font-family identification are unavailable because no OCR engine is enabled."
        ),
    )

