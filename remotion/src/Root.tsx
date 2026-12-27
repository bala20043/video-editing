import React from "react";
import { Composition } from "remotion";
import { OverlayComposition } from "./compositions/OverlayComposition";
import type { OverlayCompositionProps } from "./schemas/overlay";

const defaultProps: OverlayCompositionProps = {
  width: 1280,
  height: 720,
  fps: 30,
  duration_ms: 3000,
  overlay: {
    id: "preview",
    project_id: "preview",
    overlay_type: "title",
    template: "minimal_title",
    start_ms: 0,
    duration_ms: 3000,
    layer_index: 0,
    position: { x_pct: 50, y_pct: 50 },
    width_pct: 80,
    height_pct: 30,
    opacity: 1,
    animation_preset: "fade_in",
    entrance_animation: "fade_in",
    exit_animation: "fade_out",
    text: "FrameLab",
    font: { family: "Segoe UI", size_px: 56, weight: 700, align: "center" },
    text_color: "#FFFFFF",
    accent_color: "#38BDF8",
    background_color: "#0F172A",
    background_opacity: 0.65,
    shadow: true,
  },
};

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="OverlayComposition"
      component={OverlayComposition}
      durationInFrames={90}
      fps={30}
      width={1280}
      height={720}
      defaultProps={defaultProps}
      calculateMetadata={({ props }) => {
        const safeFps = Math.max(12, Math.min(60, props.fps || 30));
        const frames = Math.max(1, Math.round((props.duration_ms / 1000) * safeFps));
        return {
          durationInFrames: frames,
          fps: safeFps,
          width: props.width || 1280,
          height: props.height || 720,
        };
      }}
    />
  );
};

