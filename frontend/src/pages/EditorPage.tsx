import React, { useMemo, useRef, useState } from "react";
import { Pause, Play, Plus, Scissors, Trash2, Volume2 } from "lucide-react";
import { AudioDesignPanel } from "../components/audio/AudioDesignPanel";
import { framelabApi } from "../services/framelabApi";
import type { MediaAsset, OverlaySpec, Timeline, TimelineClip } from "../types/api";
import {
  computeMovedStartMs,
  computeTrimmedRangeMs,
  getActiveOverlaysAtMs,
} from "../utils/timelineMath";

interface EditorPageProps {
  projectId: string;
  assets: MediaAsset[];
  timeline: Timeline | null;
  overlays: OverlaySpec[];
  onTimelineChange: (tl: Timeline) => void;
}

interface DragState {
  clip: TimelineClip;
  mode: "move" | "trim-left" | "trim-right";
  startX: number;
  trackWidthPx: number;
  previewStartMs: number;
  previewInMs: number;
  previewOutMs: number;
}

export const EditorPage: React.FC<EditorPageProps> = ({
  projectId,
  assets,
  timeline,
  overlays,
  onTimelineChange,
}) => {
  const videoRef = useRef<HTMLVideoElement>(null);
  const trackAreaRef = useRef<HTMLDivElement>(null);
  const [playing, setPlaying] = useState(false);
  const [currentMs, setCurrentMs] = useState(0);
  const [selectedClipId, setSelectedClipId] = useState<string | null>(null);
  const [drag, setDrag] = useState<DragState | null>(null);
  const [showAudioPanel, setShowAudioPanel] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const previewAsset = useMemo(() => {
    const raw = assets.find((a) => a.role === "raw");
    return raw || assets.find((a) => a.role === "reference") || null;
  }, [assets]);

  const totalMs = useMemo(() => {
    if (!timeline || timeline.clips.length === 0) return 10000;
    return Math.max(10000, ...timeline.clips.map((c) => c.timeline_start_ms + c.duration_ms + 2000));
  }, [timeline]);

  const selectedClip: TimelineClip | null =
    timeline?.clips.find((c) => c.id === selectedClipId) || null;

  const activeOverlays = useMemo(
    () => getActiveOverlaysAtMs(overlays, currentMs),
    [overlays, currentMs]
  );

  const togglePlay = () => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) {
      v.play().catch(() => {});
      setPlaying(true);
    } else {
      v.pause();
      setPlaying(false);
    }
  };

  const handleAddFirstClip = async (asset: MediaAsset) => {
    if (!timeline) return;
    setError(null);
    const track = timeline.tracks.find((t) =>
      asset.role === "audio" ? t.track_type === "audio" : t.track_type === "video"
    );
    if (!track) return;
    const durMs = Math.max(1000, Math.round((asset.metadata.duration || 3) * 1000));
    const existingEnd = timeline.clips
      .filter((c) => c.track_id === track.id)
      .reduce((m, c) => Math.max(m, c.timeline_start_ms + c.duration_ms), 0);
    try {
      const res = await framelabApi.addClip(projectId, {
        track_id: track.id,
        media_asset_id: asset.id,
        source_in_ms: 0,
        source_out_ms: durMs,
        timeline_start_ms: existingEnd,
      });
      onTimelineChange(res.timeline);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add clip");
    }
  };

  const handleSplitSelected = async () => {
    if (!selectedClip) return;
    setError(null);
    const mid = selectedClip.timeline_start_ms + Math.floor(selectedClip.duration_ms / 2);
    try {
      const res = await framelabApi.splitClip(projectId, selectedClip.id, mid);
      onTimelineChange(res.timeline);
      setSelectedClipId(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to split clip");
    }
  };

  const handleDeleteSelected = async () => {
    if (!selectedClip) return;
    setError(null);
    try {
      const tl = await framelabApi.deleteClip(projectId, selectedClip.id);
      onTimelineChange(tl);
      setSelectedClipId(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete clip");
    }
  };

  const beginDrag = (
    e: React.PointerEvent,
    clip: TimelineClip,
    mode: "move" | "trim-left" | "trim-right"
  ) => {
    e.stopPropagation();
    setSelectedClipId(clip.id);
    const rect = trackAreaRef.current?.getBoundingClientRect();
    const trackWidthPx = rect ? rect.width : 600;
    setDrag({
      clip,
      mode,
      startX: e.clientX,
      trackWidthPx,
      previewStartMs: clip.timeline_start_ms,
      previewInMs: clip.source_in_ms,
      previewOutMs: clip.source_out_ms,
    });
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  };

  const onPointerMove = (e: React.PointerEvent) => {
    if (!drag) return;
    const dx = e.clientX - drag.startX;
    if (drag.mode === "move") {
      const nextStart = computeMovedStartMs(
        drag.clip.timeline_start_ms,
        dx,
        drag.trackWidthPx,
        totalMs
      );
      setDrag({ ...drag, previewStartMs: nextStart });
    } else {
      const edge = drag.mode === "trim-left" ? "left" : "right";
      const next = computeTrimmedRangeMs(
        drag.clip,
        edge,
        dx,
        drag.trackWidthPx,
        totalMs
      );
      setDrag({
        ...drag,
        previewStartMs: next.timeline_start_ms,
        previewInMs: next.source_in_ms,
        previewOutMs: next.source_out_ms,
      });
    }
  };

  const commitDrag = async () => {
    if (!drag) return;
    const d = drag;
    setDrag(null);

    const moved = d.previewStartMs !== d.clip.timeline_start_ms;
    const trimmed = d.previewInMs !== d.clip.source_in_ms || d.previewOutMs !== d.clip.source_out_ms;
    if (!moved && !trimmed) return;

    setError(null);
    try {
      const payload: Record<string, number> = {
        timeline_start_ms: d.previewStartMs,
      };
      if (trimmed) {
        payload.source_in_ms = d.previewInMs;
        payload.source_out_ms = d.previewOutMs;
      }
      const res = await framelabApi.updateClip(projectId, d.clip.id, payload);
      onTimelineChange(res.timeline);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Timeline edit rejected by backend");
    }
  };

  return (
    <div className="flex flex-1 flex-col overflow-hidden bg-[#090c12]">
      {/* Preview Monitor + Phase 7 Overlay Preview */}
      <div className="flex flex-1 items-center justify-center p-4">
        <div className="flex w-full max-w-[820px] flex-col overflow-hidden rounded-[10px] border border-[#29303d] bg-[#06080d] shadow-2xl">
          <div className="relative flex aspect-video items-center justify-center bg-[#121a29]">
            {previewAsset ? (
              <video
                ref={videoRef}
                src={framelabApi.mediaStreamUrl(previewAsset.stream_url)}
                className="h-full w-full object-contain"
                onPlay={() => setPlaying(true)}
                onPause={() => setPlaying(false)}
                onTimeUpdate={(e) => setCurrentMs(Math.round(e.currentTarget.currentTime * 1000))}
                controls
              />
            ) : (
              <div className="text-xs text-[#8c99ad]">
                Import a video in Reference to preview it here.
              </div>
            )}

            {/* Read-only preview of Phase 7 overlays synced to currentMs */}
            {activeOverlays.length > 0 && (
              <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center p-6">
                {activeOverlays.map((ov) => (
                  <div
                    key={ov.id}
                    className={`max-w-[80%] rounded-lg px-4 py-2 text-center shadow-lg ${
                      ov.overlay_type === "lower_third"
                        ? "mt-auto self-start border-l-4 border-[#5c85fa] bg-[#0f172a]/85 text-sm font-semibold text-white"
                        : ov.overlay_type === "caption"
                        ? "mt-auto bg-black/75 text-sm font-medium text-white"
                        : "bg-[#0f172a]/65 text-xl font-bold text-white"
                    }`}
                  >
                    {ov.text || ov.template}
                  </div>
                ))}
              </div>
            )}
          </div>
          <div className="flex items-center justify-between border-t border-[#29303d] bg-[#11151f] px-4 py-2 text-xs">
            <button
              onClick={togglePlay}
              disabled={!previewAsset}
              className="flex items-center gap-1.5 rounded-[8px] bg-[#5c85fa] px-3 py-1 font-semibold text-[#edf2fa] hover:brightness-110 disabled:opacity-40"
            >
              {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
              {playing ? "Pause" : "Play"}
            </button>
            <div className="flex items-center gap-3 text-[11px] text-[#8c99ad]">
              <span>{(currentMs / 1000).toFixed(2)}s</span>
              <span>·</span>
              <span>{overlays.length} overlay(s)</span>
              <span>·</span>
              <span>
                {timeline ? `Timeline v${timeline.version} · ${timeline.clips.length} clip(s)` : "Loading…"}
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* Multitrack Timeline with drag-to-move & drag-to-trim */}
      <div className="flex h-64 shrink-0 flex-col border-t border-[#29303d] bg-[#0d1018]">
        <div className="flex items-center justify-between border-b border-[#29303d] px-4 py-2 text-xs">
          <div className="flex items-center gap-2">
            <span className="font-semibold text-[#edf2fa]">Multitrack Timeline</span>
            {drag && (
              <span className="rounded bg-[#212e4a] px-2 py-0.5 text-[10px] text-[#5c85fa]">
                {drag.mode}: {drag.previewStartMs} ms ({drag.previewOutMs - drag.previewInMs} ms src)
              </span>
            )}
            {error && <span className="text-[11px] text-rose-300">{error}</span>}
          </div>
          <div className="flex items-center gap-2">
            {assets.slice(0, 3).map((a) => (
              <button
                key={a.id}
                onClick={() => handleAddFirstClip(a)}
                className="flex items-center gap-1 rounded-[6px] border border-[#29303d] bg-[#171c26] px-2 py-1 text-[10px] text-[#edf2fa] hover:bg-[#212938]"
              >
                <Plus className="h-3 w-3 text-[#5c85fa]" /> {a.original_filename.slice(0, 14)}
              </button>
            ))}
            <button
              onClick={() => setShowAudioPanel(true)}
              className="flex items-center gap-1 rounded-[6px] border border-[#29303d] bg-[#171c26] px-2 py-1 text-[10px] text-[#47c791] hover:bg-[#212938]"
            >
              <Volume2 className="h-3 w-3" /> Audio
            </button>
            <button
              onClick={handleSplitSelected}
              disabled={!selectedClip}
              className="flex items-center gap-1 rounded-[6px] border border-[#29303d] bg-[#171c26] px-2 py-1 text-[10px] text-[#edf2fa] hover:bg-[#212938] disabled:opacity-40"
            >
              <Scissors className="h-3 w-3 text-[#06b6d4]" /> Split
            </button>
            <button
              onClick={handleDeleteSelected}
              disabled={!selectedClip}
              className="flex items-center gap-1 rounded-[6px] border border-[#29303d] bg-[#171c26] px-2 py-1 text-[10px] text-rose-300 hover:bg-[#212938] disabled:opacity-40"
            >
              <Trash2 className="h-3 w-3" /> Delete
            </button>
          </div>
        </div>

        <div
          className="flex-1 overflow-y-auto select-none"
          onPointerMove={onPointerMove}
          onPointerUp={commitDrag}
          onPointerCancel={() => setDrag(null)}
        >
          {timeline?.tracks.map((track, tIdx) => {
            const trackClips = timeline.clips.filter((c) => c.track_id === track.id);
            return (
              <div key={track.id} className="flex h-10 border-b border-[#29303d]/60">
                <div className="flex w-32 shrink-0 items-center justify-between border-r border-[#29303d] bg-[#11151f] px-3 text-[11px]">
                  <span className="truncate font-medium text-[#edf2fa]">{track.name}</span>
                  <span className="text-[9px] uppercase text-[#8c99ad]">{track.track_type[0]}</span>
                </div>
                <div
                  ref={tIdx === 0 ? trackAreaRef : undefined}
                  className="relative flex-1 bg-[#171c26]/70"
                >
                  {trackClips.map((c) => {
                    const isDraggingThis = drag?.clip.id === c.id;
                    const displayStart = isDraggingThis ? drag.previewStartMs : c.timeline_start_ms;
                    const displayDur = isDraggingThis
                      ? Math.max(100, Math.round((drag.previewOutMs - drag.previewInMs) / (c.playback_speed || 1)))
                      : c.duration_ms;
                    const leftPct = (displayStart / totalMs) * 100;
                    const widthPct = Math.max(3, (displayDur / totalMs) * 100);
                    const isSel = c.id === selectedClipId;
                    const bgClass =
                      track.track_type === "video"
                        ? "bg-[#3b598f] border-[#5c85fa]"
                        : track.track_type === "audio"
                        ? "bg-[#1f6e5e] border-[#47c791]"
                        : "bg-[#2e295e] border-[#8c63f5]";

                    return (
                      <div
                        key={c.id}
                        style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                        onPointerDown={(e) => beginDrag(e, c, "move")}
                        className={`group absolute top-1.5 bottom-1.5 flex cursor-grab items-center overflow-hidden rounded-[4px] border text-[10px] font-medium text-[#edf2fa] active:cursor-grabbing ${bgClass} ${
                          isSel ? "ring-2 ring-white" : ""
                        }`}
                      >
                        <div
                          onPointerDown={(e) => beginDrag(e, c, "trim-left")}
                          title="Drag to trim start"
                          className="h-full w-2 shrink-0 cursor-ew-resize bg-white/15 hover:bg-white/50"
                        />
                        <span className="truncate px-1.5">
                          {c.label || c.id.slice(0, 6)} ({displayDur}ms)
                        </span>
                        <div
                          onPointerDown={(e) => beginDrag(e, c, "trim-right")}
                          title="Drag to trim end"
                          className="ml-auto h-full w-2 shrink-0 cursor-ew-resize bg-white/15 hover:bg-white/50"
                        />
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {showAudioPanel && (
        <AudioDesignPanel
          projectId={projectId}
          assets={assets}
          onClose={() => setShowAudioPanel(false)}
        />
      )}
    </div>
  );
};
