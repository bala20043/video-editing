import type { OverlaySpec, TimelineClip } from "../types/api";

export function clampStartMs(rawMs: number): number {
  if (!Number.isFinite(rawMs)) return 0;
  return Math.max(0, Math.round(rawMs));
}

export function computeMovedStartMs(
  originalStartMs: number,
  deltaPx: number,
  trackWidthPx: number,
  totalDurationMs: number
): number {
  if (trackWidthPx <= 0 || totalDurationMs <= 0) return originalStartMs;
  const deltaMs = (deltaPx / trackWidthPx) * totalDurationMs;
  return clampStartMs(originalStartMs + deltaMs);
}

export function computeTrimmedRangeMs(
  clip: Pick<TimelineClip, "source_in_ms" | "source_out_ms" | "timeline_start_ms" | "playback_speed">,
  edge: "left" | "right",
  deltaPx: number,
  trackWidthPx: number,
  totalDurationMs: number,
  minDurationMs: number = 200
): { source_in_ms: number; source_out_ms: number; timeline_start_ms: number } {
  if (trackWidthPx <= 0 || totalDurationMs <= 0) {
    return {
      source_in_ms: clip.source_in_ms,
      source_out_ms: clip.source_out_ms,
      timeline_start_ms: clip.timeline_start_ms,
    };
  }
  const speed = clip.playback_speed > 0 ? clip.playback_speed : 1;
  const deltaTimelineMs = Math.round((deltaPx / trackWidthPx) * totalDurationMs);
  const deltaSourceMs = Math.round(deltaTimelineMs * speed);
  const minSourceSpan = Math.max(100, Math.round(minDurationMs * speed));

  if (edge === "left") {
    const newIn = Math.max(0, Math.min(clip.source_out_ms - minSourceSpan, clip.source_in_ms + deltaSourceMs));
    const appliedSourceDelta = newIn - clip.source_in_ms;
    const appliedTimelineDelta = Math.round(appliedSourceDelta / speed);
    return {
      source_in_ms: newIn,
      source_out_ms: clip.source_out_ms,
      timeline_start_ms: clampStartMs(clip.timeline_start_ms + appliedTimelineDelta),
    };
  }

  const newOut = Math.max(clip.source_in_ms + minSourceSpan, clip.source_out_ms + deltaSourceMs);
  return {
    source_in_ms: clip.source_in_ms,
    source_out_ms: newOut,
    timeline_start_ms: clip.timeline_start_ms,
  };
}

export function getActiveOverlaysAtMs(overlays: OverlaySpec[], currentMs: number): OverlaySpec[] {
  return overlays.filter(
    (ov) => currentMs >= ov.start_ms && currentMs <= ov.start_ms + ov.duration_ms
  );
}

