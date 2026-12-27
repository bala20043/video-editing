import assert from "node:assert/strict";
import test from "node:test";

// Mirrors src/utils/timelineMath.ts pure integer-ms helpers (zero extra test deps needed)
function clampStartMs(rawMs) {
  if (!Number.isFinite(rawMs)) return 0;
  return Math.max(0, Math.round(rawMs));
}

function computeMovedStartMs(originalStartMs, deltaPx, trackWidthPx, totalDurationMs) {
  if (trackWidthPx <= 0 || totalDurationMs <= 0) return originalStartMs;
  return clampStartMs(originalStartMs + (deltaPx / trackWidthPx) * totalDurationMs);
}

function computeTrimmedRangeMs(clip, edge, deltaPx, trackWidthPx, totalDurationMs, minDurationMs = 200) {
  const speed = clip.playback_speed > 0 ? clip.playback_speed : 1;
  const deltaTimelineMs = Math.round((deltaPx / trackWidthPx) * totalDurationMs);
  const deltaSourceMs = Math.round(deltaTimelineMs * speed);
  const minSourceSpan = Math.max(100, Math.round(minDurationMs * speed));
  if (edge === "left") {
    const newIn = Math.max(0, Math.min(clip.source_out_ms - minSourceSpan, clip.source_in_ms + deltaSourceMs));
    const appliedTimelineDelta = Math.round((newIn - clip.source_in_ms) / speed);
    return { source_in_ms: newIn, source_out_ms: clip.source_out_ms, timeline_start_ms: clampStartMs(clip.timeline_start_ms + appliedTimelineDelta) };
  }
  const newOut = Math.max(clip.source_in_ms + minSourceSpan, clip.source_out_ms + deltaSourceMs);
  return { source_in_ms: clip.source_in_ms, source_out_ms: newOut, timeline_start_ms: clip.timeline_start_ms };
}

function getActiveOverlaysAtMs(overlays, currentMs) {
  return overlays.filter((ov) => currentMs >= ov.start_ms && currentMs <= ov.start_ms + ov.duration_ms);
}

test("computeMovedStartMs clamps negative positions to 0", () => {
  assert.equal(computeMovedStartMs(500, -200, 1000, 10000), 0);
  assert.equal(computeMovedStartMs(500, 100, 1000, 10000), 1500);
});

test("computeTrimmedRangeMs trims left & right edges preserving min duration", () => {
  const clip = { source_in_ms: 1000, source_out_ms: 4000, timeline_start_ms: 500, playback_speed: 1 };
  const left = computeTrimmedRangeMs(clip, "left", 100, 1000, 10000);
  assert.equal(left.source_in_ms, 2000);
  assert.equal(left.timeline_start_ms, 1500);

  const clampedLeft = computeTrimmedRangeMs(clip, "left", 900, 1000, 10000);
  assert.equal(clampedLeft.source_in_ms, 3800);

  const right = computeTrimmedRangeMs(clip, "right", -100, 1000, 10000);
  assert.equal(right.source_out_ms, 3000);
});

test("getActiveOverlaysAtMs filters overlays by integer-ms window", () => {
  const overlays = [
    { id: "1", start_ms: 0, duration_ms: 2000, text: "Intro" },
    { id: "2", start_ms: 3000, duration_ms: 1500, text: "வணக்கம்" },
  ];
  assert.deepEqual(getActiveOverlaysAtMs(overlays, 1000).map((o) => o.id), ["1"]);
  assert.deepEqual(getActiveOverlaysAtMs(overlays, 2500).map((o) => o.id), []);
  assert.deepEqual(getActiveOverlaysAtMs(overlays, 3500).map((o) => o.id), ["2"]);
});

