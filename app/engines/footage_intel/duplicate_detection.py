"""Exact (SHA-256) and near-duplicate (compact average-hash) detection without deleting files."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from app.engines.footage_intel.models import DuplicateMatch, RawVideoMetadata


def compute_ahash(image_path: Path, hash_size: int = 8) -> np.ndarray:
    """Compute a compact 8x8 perceptual average hash boolean vector."""
    with Image.open(image_path) as im:
        small = im.convert("L").resize((hash_size, hash_size))
        arr = np.asarray(small, dtype=np.float32)
    return (arr >= float(np.mean(arr))).flatten()


def detect_duplicates(
    metadata_list: list[RawVideoMetadata],
    representative_frames: dict[str, list[Path]],
    near_dup_threshold: float = 0.90,
) -> list[DuplicateMatch]:
    """Detect exact duplicates via SHA-256 and visually similar clips via compact average hashes.

    Never modifies or deletes any files.
    """
    matches: list[DuplicateMatch] = []
    exact_pairs: set[tuple[str, str]] = set()

    # Exact duplicate check via SHA-256
    n = len(metadata_list)
    for i in range(n):
        for j in range(i + 1, n):
            a, b = metadata_list[i], metadata_list[j]
            if a.sha256 and b.sha256 and a.sha256 == b.sha256:
                pair = (a.asset_id, b.asset_id)
                exact_pairs.add(pair)
                matches.append(
                    DuplicateMatch(
                        asset_id_a=a.asset_id,
                        asset_id_b=b.asset_id,
                        match_type="exact_duplicate",
                        similarity=1.0,
                        note=f"Identical SHA-256 hash for '{a.filename}' and '{b.filename}'.",
                    )
                )

    # Compute compact frame hashes (up to 4 frames per asset)
    hashes: dict[str, list[np.ndarray]] = {}
    for meta in metadata_list:
        fps = representative_frames.get(meta.asset_id) or []
        if fps:
            hashes[meta.asset_id] = [compute_ahash(fp) for fp in fps[:4]]

    for i in range(n):
        for j in range(i + 1, n):
            a, b = metadata_list[i], metadata_list[j]
            if (a.asset_id, b.asset_id) in exact_pairs:
                continue
            ha = hashes.get(a.asset_id) or []
            hb = hashes.get(b.asset_id) or []
            if not ha or not hb:
                continue
            # Best average similarity across aligned prefix frames
            k = min(len(ha), len(hb))
            sims = [float(np.mean(ha[idx] == hb[idx])) for idx in range(k)]
            best_sim = round(sum(sims) / len(sims), 4)
            if best_sim >= near_dup_threshold:
                matches.append(
                    DuplicateMatch(
                        asset_id_a=a.asset_id,
                        asset_id_b=b.asset_id,
                        match_type="near_duplicate",
                        similarity=best_sim,
                        note=(
                            f"Sampled frame average-hash similarity {best_sim:.2f} between "
                            f"'{a.filename}' and '{b.filename}' (visual heuristic, not deleted)."
                        ),
                    )
                )
    return matches

