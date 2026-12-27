import React from "react";
import { interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { combineEntranceExit } from "../animations/presets";
import type { OverlaySpec } from "../schemas/overlay";

export const MotionGraphic: React.FC<{ overlay: OverlaySpec }> = ({ overlay }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();

  const tr = combineEntranceExit(
    overlay.entrance_animation || "scale_in",
    overlay.exit_animation || "fade_out",
    frame,
    durationInFrames
  );
  const progress = interpolate(frame, [0, Math.max(1, durationInFrames - 1)], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  const kind = overlay.graphic_kind || "rect";

  if (kind === "progress_bar") {
    return (
      <div
        style={{
          position: "absolute",
          left: `${overlay.position.x_pct}%`,
          top: `${overlay.position.y_pct}%`,
          transform: "translate(-50%, -50%)",
          width: `${overlay.width_pct}%`,
          height: 10,
          backgroundColor: "rgba(255,255,255,0.22)",
          borderRadius: 999,
          overflow: "hidden",
          opacity: overlay.opacity,
        }}
      >
        <div
          style={{
            height: "100%",
            width: `${progress * 100}%`,
            backgroundColor: overlay.accent_color,
          }}
        />
      </div>
    );
  }

  if (kind === "counter") {
    const startVal = overlay.counter_from ?? 0;
    const endVal = overlay.counter_to ?? 100;
    const val = Math.round(startVal + (endVal - startVal) * progress);
    return (
      <div
        style={{
          position: "absolute",
          left: `${overlay.position.x_pct}%`,
          top: `${overlay.position.y_pct}%`,
          transform: `translate(-50%, -50%) scale(${tr.scale})`,
          opacity: overlay.opacity * tr.opacity,
          fontFamily: `'${overlay.font.family}', 'Nirmala UI', sans-serif`,
          fontSize: overlay.font.size_px,
          fontWeight: overlay.font.weight,
          color: overlay.accent_color,
          textShadow: "0 4px 16px rgba(0,0,0,0.5)",
        }}
      >
        {val}
        {overlay.text ? ` ${overlay.text}` : ""}
      </div>
    );
  }

  if (kind === "circle") {
    return (
      <div
        style={{
          position: "absolute",
          left: `${overlay.position.x_pct}%`,
          top: `${overlay.position.y_pct}%`,
          width: 140,
          height: 140,
          borderRadius: "50%",
          border: `5px solid ${overlay.accent_color}`,
          transform: `translate(-50%, -50%) scale(${tr.scale})`,
          opacity: overlay.opacity * tr.opacity,
        }}
      />
    );
  }

  if (kind === "line" || kind === "divider") {
    return (
      <div
        style={{
          position: "absolute",
          left: `${overlay.position.x_pct}%`,
          top: `${overlay.position.y_pct}%`,
          width: `${overlay.width_pct}%`,
          height: 4,
          borderRadius: 2,
          backgroundColor: overlay.accent_color,
          transform: `translate(-50%, -50%) scaleX(${tr.scale})`,
          opacity: overlay.opacity * tr.opacity,
        }}
      />
    );
  }

  // rect / callout / highlight
  const bgAlpha = Math.round(Math.max(0.15, Math.min(1, overlay.background_opacity || 0.75)) * 255)
    .toString(16)
    .padStart(2, "0");

  return (
    <div
      style={{
        position: "absolute",
        left: `${overlay.position.x_pct}%`,
        top: `${overlay.position.y_pct}%`,
        transform: `translate(-50%, -50%) translate(${tr.translateX}px, ${tr.translateY}px) scale(${tr.scale})`,
        opacity: overlay.opacity * tr.opacity,
        minWidth: 160,
        maxWidth: `${overlay.width_pct}%`,
        padding: "14px 24px",
        borderRadius: 10,
        backgroundColor: `${overlay.background_color}${bgAlpha}`,
        border: `2px solid ${overlay.accent_color}`,
        fontFamily: `'${overlay.font.family}', 'Nirmala UI', 'Latha', sans-serif`,
        fontSize: overlay.font.size_px,
        fontWeight: overlay.font.weight,
        color: overlay.text_color,
      }}
    >
      {overlay.text}
    </div>
  );
};

