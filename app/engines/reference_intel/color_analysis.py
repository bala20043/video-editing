"""Low-RAM colour palette, brightness, contrast, saturation & warm/cool analysis."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image

from app.engines.reference_intel.models import ColorProfile, PaletteColor

MAX_EVEN_FRAMES = 12


def compute_sample_timestamps(
    duration_sec: float,
    cut_timestamps: list[float] | None = None,
    max_even: int = MAX_EVEN_FRAMES,
    max_scene_bonus: int = 4,
) -> list[float]:
    """Choose <=12 evenly distributed timestamps plus up to 4 scene-change samples."""
    if duration_sec <= 0:
        return [0.0]

    count = min(max_even, max(1, int(round(duration_sec * 2)))) if duration_sec < 6.0 else max_even
    count = max(1, min(max_even, count))
    if count == 1:
        ts_list = [round(duration_sec * 0.5, 3)]
    else:
        step = duration_sec / (count + 1)
        ts_list = [round(step * (i + 1), 3) for i in range(count)]

    if cut_timestamps:
        extras: list[float] = []
        for c in cut_timestamps[:max_scene_bonus]:
            cand = round(min(max(0.05, c + 0.12), max(0.05, duration_sec - 0.05)), 3)
            if all(abs(cand - existing) >= 0.2 for existing in ts_list + extras):
                extras.append(cand)
        ts_list.extend(extras)

    return sorted(ts_list)


def extract_sampled_frames(
    video_path: Path,
    timestamps: list[float],
    out_dir: Path,
    max_width: int = 320,
    timeout_per_frame_sec: int = 15,
    cancel_check: Callable[[], bool] | None = None,
) -> list[tuple[float, Path]]:
    """Extract compact low-res PNG frames at requested timestamps using FFmpeg fast seek."""
    out_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = os.environ.get("FRAMELAB_FFMPEG_PATH") or shutil.which("ffmpeg") or "ffmpeg"
    extracted: list[tuple[float, Path]] = []

    for idx, ts in enumerate(timestamps):
        if cancel_check and cancel_check():
            raise InterruptedError("Cancelled during frame extraction.")
        frame_path = out_dir / f"frame_{idx:03d}.png"
        cmd = [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel", "error",
            "-ss", f"{ts:.3f}",
            "-i", str(video_path),
            "-frames:v", "1",
            "-vf", f"scale='min({max_width},iw)':-2:flags=fast_bilinear",
            str(frame_path),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_per_frame_sec)
        except FileNotFoundError as exc:
            raise RuntimeError("ffmpeg executable not found in PATH.") from exc
        except subprocess.TimeoutExpired:
            continue

        if proc.returncode == 0 and frame_path.is_file() and frame_path.stat().st_size > 0:
            extracted.append((ts, frame_path))

    return extracted


def _rgb_to_hex(rgb: tuple[int, int, int] | list[int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(int(rgb[0]), int(rgb[1]), int(rgb[2]))


def _extract_dominant_palette(rgb_pixels: np.ndarray, top_k: int = 5) -> list[PaletteColor]:
    """Fast median-cut quantization via Pillow on a compact sample — no sklearn/OpenCV needed."""
    if rgb_pixels.size == 0:
        return []
    # Cap sample size to keep RAM tiny
    total = rgb_pixels.shape[0]
    side = min(128, max(8, int(np.sqrt(total))))
    sample_count = side * side
    if total > sample_count:
        idx = np.linspace(0, total - 1, sample_count, dtype=np.int64)
        sample = rgb_pixels[idx]
    else:
        pad = sample_count - total
        sample = np.vstack([rgb_pixels, rgb_pixels[:pad]]) if pad > 0 else rgb_pixels

    arr = sample.reshape((side, side, 3)).astype(np.uint8)
    img = Image.fromarray(arr, mode="RGB").quantize(colors=top_k, method=Image.Quantize.MEDIANCUT)
    palette = img.getpalette() or []
    counts = img.getcolors(maxcolors=top_k + 4) or []
    if not counts:
        return []

    total_px = sum(c for c, _ in counts) or 1
    counts.sort(key=lambda item: item[0], reverse=True)
    result: list[PaletteColor] = []
    for cnt, color_idx in counts[:top_k]:
        base = color_idx * 3
        if base + 2 >= len(palette):
            continue
        rgb = [int(palette[base]), int(palette[base + 1]), int(palette[base + 2])]
        result.append(PaletteColor(hex=_rgb_to_hex(rgb), rgb=rgb, share=round(cnt / total_px, 4)))
    return result


def analyze_colors(frame_paths: list[Path]) -> ColorProfile:
    """Compute brightness, contrast, saturation, warm/cool tendency & dominant palette."""
    if not frame_paths:
        return ColorProfile(sampled_frame_count=0)

    sampled_chunks: list[np.ndarray] = []
    brightness_vals: list[float] = []
    contrast_vals: list[float] = []
    saturation_vals: list[float] = []
    warmth_vals: list[float] = []
    shadow_ratios: list[float] = []
    highlight_ratios: list[float] = []
    shadow_means: list[float] = []
    highlight_means: list[float] = []

    for fp in frame_paths:
        with Image.open(fp) as im:
            rgb_img = im.convert("RGB")
            arr = np.asarray(rgb_img, dtype=np.float32) / 255.0

        # ITU-R BT.709 luminance
        luma = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
        brightness_vals.append(float(np.mean(luma)))
        contrast_vals.append(float(np.std(luma)))

        # HSV saturation approximation: (max - min) / max
        cmax = np.max(arr, axis=2)
        cmin = np.min(arr, axis=2)
        sat = np.where(cmax > 1e-4, (cmax - cmin) / np.maximum(cmax, 1e-4), 0.0)
        saturation_vals.append(float(np.mean(sat)))

        # Warm/cool score: mean(R - B) normalized to [-1, 1]
        warmth_vals.append(float(np.mean(arr[:, :, 0] - arr[:, :, 2])))

        shadows = luma < 0.25
        highlights = luma > 0.75
        shadow_ratios.append(float(np.mean(shadows)))
        highlight_ratios.append(float(np.mean(highlights)))
        if np.any(shadows):
            shadow_means.append(float(np.mean(luma[shadows])))
        if np.any(highlights):
            highlight_means.append(float(np.mean(luma[highlights])))

        # Subsample up to 2048 pixels per frame for dominant palette
        flat = (arr.reshape(-1, 3) * 255.0).astype(np.uint8)
        if flat.shape[0] > 2048:
            step = max(1, flat.shape[0] // 2048)
            flat = flat[::step][:2048]
        sampled_chunks.append(flat)

    all_px = np.vstack(sampled_chunks) if sampled_chunks else np.empty((0, 3), dtype=np.uint8)
    palette = _extract_dominant_palette(all_px, top_k=5)

    mean_warmth = round(float(np.mean(warmth_vals)), 4)
    if mean_warmth >= 0.05:
        tendency = "warm"
    elif mean_warmth <= -0.05:
        tendency = "cool"
    else:
        tendency = "neutral"

    return ColorProfile(
        sampled_frame_count=len(frame_paths),
        dominant_palette=palette,
        average_brightness=round(float(np.mean(brightness_vals)), 4),
        contrast_estimate=round(min(1.0, float(np.mean(contrast_vals)) * 2.0), 4),
        saturation_estimate=round(float(np.mean(saturation_vals)), 4),
        warm_cool_tendency=tendency,  # type: ignore[arg-type]
        warmth_score=max(-1.0, min(1.0, mean_warmth)),
        shadow_ratio=round(float(np.mean(shadow_ratios)), 4),
        highlight_ratio=round(float(np.mean(highlight_ratios)), 4),
        shadow_mean_luma=round(float(np.mean(shadow_means)), 4) if shadow_means else None,
        highlight_mean_luma=round(float(np.mean(highlight_means)), 4) if highlight_means else None,
    )

