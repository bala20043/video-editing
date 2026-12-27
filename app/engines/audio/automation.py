"""Volume keyframe validation & FFmpeg piecewise-linear expression builder."""

from __future__ import annotations

from app.engines.audio.models import VolumeKeyframe


def normalize_keyframes(raw_kfs: list[dict] | list[VolumeKeyframe]) -> list[VolumeKeyframe]:
    """Validate, bound, deduplicate by integer time_ms, and sort ascending."""
    by_time: dict[int, VolumeKeyframe] = {}
    for item in raw_kfs or []:
        kf = item if isinstance(item, VolumeKeyframe) else VolumeKeyframe.model_validate(item)
        by_time[int(kf.time_ms)] = kf
    return [by_time[t] for t in sorted(by_time.keys())]


def build_volume_expression(keyframes: list[VolumeKeyframe], base_volume: float = 1.0) -> str | None:
    """Convert sorted VolumeKeyframes into an FFmpeg `volume` filter expression (eval=frame).

    Returns None when no dynamic keyframes exist (caller can use static `volume=...`).
    """
    kfs = normalize_keyframes(keyframes)
    if not kfs:
        return None
    if len(kfs) == 1:
        val = max(0.0, min(2.0, kfs[0].volume * base_volume))
        return f"{val:.4f}"

    # Build nested if(lt(t, t1), lerp(...), ...) expression
    expr = f"{max(0.0, min(2.0, kfs[-1].volume * base_volume)):.4f}"
    for i in range(len(kfs) - 2, -1, -1):
        t0 = kfs[i].time_ms / 1000.0
        t1 = kfs[i + 1].time_ms / 1000.0
        v0 = max(0.0, min(2.0, kfs[i].volume * base_volume))
        v1 = max(0.0, min(2.0, kfs[i + 1].volume * base_volume))
        span = max(0.001, t1 - t0)
        slope = (v1 - v0) / span
        seg = f"({v0:.4f}+({slope:.4f})*(t-{t0:.3f}))"
        expr = f"if(lt(t,{t1:.3f}),{seg},{expr})"

    first_t = kfs[0].time_ms / 1000.0
    first_v = max(0.0, min(2.0, kfs[0].volume * base_volume))
    return f"if(lt(t,{first_t:.3f}),{first_v:.4f},{expr})"

